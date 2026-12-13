r"""Phone page barcode & QR scanner tests (Task 04, QWebEngine).

Covers:
1. Barcode field renders with a "Scan code" button and an LTR text input (dir="ltr", maxLength=250)
   in both free-photo form and capture-job sheet.
2. window.BIRUNI_SCAN_TEST fills the barcode answer (and triggers state update + vibration).
3. Manual entry always works and passes checkForm / answers().
4. Duplicate warning ("This code was already scanned in this job.") appears when the same code
   already exists in another item of the job, clears when changed, and still allows saving/submission.
5. Barcode value cleaning matches Python capture.clean_values identically across edge cases.
6. Room scan uses scanStart when native BarcodeDetector is absent (delete window.BarcodeDetector),
   and resolves the room through the shared scanner.
7. Worker flow fetches zxing_reader.wasm once, verifies SHA-256 against SCAN_WASM_SHA, sends
   {wasm: ArrayBuffer} once, downscales frames to <= 640 px wide, delivers {text, format}, and
   stops tracks on scanStop().
8. Hash mismatch and missing wasm (404) show "The code reader could not be loaded - type the code."
   and fall back to typing cleanly.
9. Zero CSP violations under strict bridge.with_csp(), and no inline styles/handlers in page_scan.HTML.

Run:  engine\bin\python-qgis.bat tests\test_barcode_phone.py
"""
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = "--disable-gpu --no-sandbox"

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "app", "plugins"))
sys.path.insert(0, os.path.join(ROOT, "app", "python"))

from qgis.PyQt.QtCore import QCoreApplication, Qt, QUrl  # noqa: E402
from qgis.PyQt.QtWebEngineCore import (  # noqa: E402
    QWebEnginePage,
    QWebEngineProfile,
    QWebEngineSettings,
    QWebEngineUrlRequestInterceptor,
)
from qgis.PyQt.QtWidgets import QApplication  # noqa: E402

from biruni.field_photos import bridge, capture, drive_page, handover, page_scan, server  # noqa: E402

QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
app = QApplication.instance() or QApplication(sys.argv)

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def wait(pred, timeout=15):
    t0 = time.time()
    while time.time() - t0 < timeout:
        app.processEvents()
        v = pred()
        if v:
            return v
        time.sleep(0.03)
    return pred()


print("=== Barcode Scanner Feature 3 Phone Test (QWebEngine) ===", flush=True)
work = tempfile.mkdtemp(prefix="biruni_barcode_phone_")

try:
    # ---- 0. Static CSP / module hygiene checks -----------------------------------------------------------
    check(
        "style=" not in page_scan.HTML.lower()
        and not re.search(r"\bon[a-z]+\s*=", page_scan.HTML, re.IGNORECASE)
        and "<script" not in page_scan.HTML.lower(),
        "page_scan.HTML has no inline styles, inline event handlers, or script tags",
    )
    en_scan_texts = page_scan.texts(lambda s: s)
    expected_en = {
        "scanCode": "Scan code",
        "scanHint": "Point the camera at the barcode or QR code",
        "scanTypeInstead": "Type the code instead",
        "scanPreparing": "Preparing the code reader…",
        "scanLoadErr": "The code reader could not be loaded - type the code.",
        "scanDup": "This code was already scanned in this job.",
    }
    check(
        all(en_scan_texts.get(k) == v for k, v in expected_en.items()),
        f"page_scan.texts(tr) exposes all required English strings ({en_scan_texts})",
    )

    key = bridge.new_key()
    sk_b64, pin = bridge.identity(key)
    hk = handover.HandoverKey(os.path.join(work, "cert"))

    bridge.RELAYS = ()
    bridge.LEGACY_RELAYS = ()
    bridge.MQTT = ()
    bridge.LEGACY_MQTT = ()
    bridge.NTFY = ""
    bridge.OWN = ""

    raw_page = bridge.phone_page(server.all_phone_texts())
    csp_page = bridge.with_csp(raw_page, connect=(drive_page.API,), frames=(drive_page.HELPER,))

    class _OfflineInterceptor(QWebEngineUrlRequestInterceptor):
        def interceptRequest(self, info):
            host = info.requestUrl().host().lower()
            if host and host not in ("127.0.0.1", "localhost"):
                info.block(True)

    profile = QWebEngineProfile()
    interceptor = _OfflineInterceptor()
    profile.setUrlRequestInterceptor(interceptor)
    page = QWebEnginePage(profile)
    page.settings().setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, True)
    csp_errors = []

    def _on_console(lv, msg, ln, src):
        print("  js:", msg, ln, flush=True)
        if "Content Security Policy" in msg:
            csp_errors.append(msg)

    page.javaScriptConsoleMessage = _on_console

    full_link = f"https://photos.biruni-gis.com/p/#k={key}&i={pin}&l=en&d=1&pk={hk.public}"

    def load_page():
        ready = []
        page.loadFinished.connect(ready.append)
        page.setHtml(csp_page, QUrl(full_link))
        ok = wait(lambda: bool(ready), 15)
        try:
            page.loadFinished.disconnect(ready.append)
        except Exception:
            pass
        return ok

    def js(code):
        box = []
        page.runJavaScript(code, box.append)
        wait(lambda: bool(box), 10)
        return box[0] if box else None

    def ajs(expr, timeout=20):
        page.runJavaScript(
            "window.__r=undefined;(async()=>{try{window.__r=JSON.stringify(await (%s))}"
            "catch(e){window.__r=JSON.stringify('error '+(e&&e.stack||e))}})()" % expr
        )
        wait(lambda: js("window.__r!==undefined") is True, timeout)
        v = js("window.__r")
        return json.loads(v) if isinstance(v, str) else None

    check(load_page(), "phone page loaded in QWebEngine with strict CSP")
    check(
        wait(
            lambda: js(
                "typeof scanField==='function' && typeof scanCan==='function' && "
                "typeof scanStart==='function' && typeof scanStop==='function' && !!db"
            )
            is True,
            10,
        ),
        "scanner hooks exposed and IndexedDB ready",
    )

    # ---- 1. Barcode field renders with LTR input (maxLength=250) and "Scan code" button ------------------
    r_render = ajs(
        """(async()=>{
         FORM=[{name:'asset_tag',label:'Asset tag',type:'barcode',req:true,keep:false}];
         vals={};
         drawForm();
         const fld=document.querySelector('#form .fld[data-name="asset_tag"]');
         const inp=fld&&fld.querySelector('input.in');
         const btn=fld&&fld.querySelector('button.scanBtn');
         return {
          hasFld:!!fld,
          hasInp:!!inp,
          dir:inp?inp.dir:'',
          maxLen:inp?inp.maxLength:0,
          hasBtn:!!btn,
          btnText:btn?btn.textContent:'',
         };
        })()"""
    )
    check(
        isinstance(r_render, dict)
        and r_render["hasFld"]
        and r_render["hasInp"]
        and r_render["dir"] == "ltr"
        and r_render["maxLen"] == 250
        and r_render["hasBtn"]
        and r_render["btnText"] == "Scan code",
        f"barcode field renders with LTR input (maxLength=250) and Scan code button ({r_render})",
    )

    # ---- 2. window.BIRUNI_SCAN_TEST fills the answer and vibrates ---------------------------------------
    r_test_scan = ajs(
        """(async()=>{
         let vib=null;
         navigator.vibrate=v=>{vib=v;return true};
         window.BIRUNI_SCAN_TEST=async()=>({text:'  POLE-0042\\tA\\n',format:'Code128'});
         const btn=document.querySelector('#form .fld[data-name="asset_tag"] button.scanBtn');
         btn.click();
         await new Promise(r=>setTimeout(r,60));
         const inp=document.querySelector('#form .fld[data-name="asset_tag"] input.in');
         const ans=answers();
         delete window.BIRUNI_SCAN_TEST;
         return {inpVal:inp.value,valMap:vals.asset_tag,ans:ans,vib:vib};
        })()"""
    )
    check(
        isinstance(r_test_scan, dict)
        and r_test_scan["inpVal"] == "POLE-0042 A"
        and r_test_scan["valMap"] == "POLE-0042 A"
        and r_test_scan["ans"] == {"asset_tag": "POLE-0042 A"}
        and r_test_scan["vib"] == 25,
        f"BIRUNI_SCAN_TEST fills cleaned answer and vibrates ({r_test_scan})",
    )

    # ---- 3. Manual entry works --------------------------------------------------------------------------
    r_manual = ajs(
        """(async()=>{
         const inp=document.querySelector('#form .fld[data-name="asset_tag"] input.in');
         inp.value='MANUAL-9988';
         inp.dispatchEvent(new Event('input',{bubbles:true}));
         return {valMap:vals.asset_tag,ans:answers()};
        })()"""
    )
    check(
        isinstance(r_manual, dict)
        and r_manual["valMap"] == "MANUAL-9988"
        and r_manual["ans"] == {"asset_tag": "MANUAL-9988"},
        f"manual barcode entry updates form state and passes answers() ({r_manual})",
    )

    # ---- 4. Duplicate warning appears in a capture job and still allows saving ---------------------------
    cap_payload = {
        "schemas": {
            "assets@1": {
                "biruni_capture": 1,
                "id": "assets",
                "rev": 1,
                "title": "Asset scan",
                "job": [],
                "nodes": [
                    {
                        "id": "unit",
                        "label": "Asset",
                        "req": True,
                        "repeat": {"min": 2, "max": 10},
                        "photos": [0, 2],
                        "q": [
                            {
                                "name": "asset_code",
                                "label": "Asset code",
                                "type": "barcode",
                                "req": True,
                                "keep": False,
                            }
                        ],
                    }
                ],
            }
        },
        "jobs": [{"id": "JOB-BC-01", "title": "Meter audit", "s": "assets@1", "st": "open"}],
    }
    r_dup = ajs(
        f"""(async()=>{{
         setGuide({{v:2,items:[],cap:{json.dumps(cap_payload)}}});
         const keys=Object.keys(CAPST.inst).map(iid=>iid+':unit');
         const k1=keys[0],k2=keys[1];
         window.BIRUNI_SCAN_TEST=()=>'METER-777';
         capOpen(k1);
         const btn1=document.querySelector('#capForm .fld[data-name="asset_code"] button.scanBtn');
         btn1.click();
         await new Promise(r=>setTimeout(r,50));
         const dup1Visible=!document.querySelector('#capForm .fld[data-name="asset_code"] .scanDup').classList.contains('hide');
         capCloseSheet();

         capOpen(k2);
         const btn2=document.querySelector('#capForm .fld[data-name="asset_code"] button.scanBtn');
         btn2.click();
         await new Promise(r=>setTimeout(r,50));
         const dupEl2=document.querySelector('#capForm .fld[data-name="asset_code"] .scanDup');
         const dup2Visible=!dupEl2.classList.contains('hide');
         const dup2Text=dupEl2.textContent;
         const checkedAllow=checkForm(CAPSHEET.q,CAPSHEET.vmap,$('capForm'));

         const inp2=document.querySelector('#capForm .fld[data-name="asset_code"] input.in');
         inp2.value='METER-888';
         inp2.dispatchEvent(new Event('input',{{bubbles:true}}));
         const dup2Cleared=dupEl2.classList.contains('hide');

         inp2.value='  METER-777\\t';
         inp2.dispatchEvent(new Event('input',{{bubbles:true}}));
         const dup2Manual=!dupEl2.classList.contains('hide');
         capCloseSheet();
         delete window.BIRUNI_SCAN_TEST;
         setGuide({{v:3,items:[],cap:null}});
         return {{
          kCount:keys.length,
          dup1Visible,
          dup2Visible,
          dup2Text,
          checkedAllow,
          dup2Cleared,
          dup2Manual,
         }};
        }})()"""
    )
    check(
        isinstance(r_dup, dict)
        and r_dup["kCount"] >= 2
        and r_dup["dup1Visible"] is False
        and r_dup["dup2Visible"] is True
        and r_dup["dup2Text"] == "This code was already scanned in this job."
        and r_dup["checkedAllow"] == {"asset_code": "METER-777"}
        and r_dup["dup2Cleared"] is True
        and r_dup["dup2Manual"] is True,
        f"duplicate warning shows on repeated code (scan & manual), clears on change, and still allows saving ({r_dup})",
    )

    # ---- 5. Value cleaning parity: JS (scanClean, checkForm, capCleanVal) == Python capture.clean_values -
    bc_q = capture.clean_questions([{"name": "code", "label": "Code", "type": "barcode", "req": False}])
    samples = [
        "ABC-123",
        "  leading and trailing  ",
        "A\x00B\x01C\tD\nE\rF\x1fG\x7fH\x80I\x9fJ",
        "\x00\x07\t\r\n\x7f\x85\x9f",
        "   ",
        "",
        "  " + ("X" * 300) + "\n",
        "QR\x0bVALUE\x0c2026",
        "  =SUM(A1:A2)  ",
        "مقياس-101\tA",
        ("A" * 249) + "\t" + ("B" * 20),
    ]
    js_cleaned = ajs(
        f"""(async()=>{{
         const samples={json.dumps(samples, ensure_ascii=False)};
         const q={{name:'code',label:'Code',type:'barcode',req:false}};
         return samples.map(s=>{{
          const sc=scanClean(s);
          const cf=checkForm([q],{{code:s}},null);
          const cv=capCleanVal(q,s);
          return {{
           scanClean:sc,
           checkForm:cf&&('code' in cf)?cf.code:'',
           capCleanVal:cv===undefined?'':cv,
          }};
         }});
        }})()"""
    )
    mismatches = []
    for raw, jrow in zip(samples, js_cleaned or []):
        py_dict = capture.clean_values(bc_q, {"code": raw})
        py_val = py_dict.get("code", "")
        srv_dict = server.clean_values(bc_q, {"code": raw})
        srv_val = srv_dict.get("code", "")
        if not (
            jrow["scanClean"] == py_val == srv_val
            and jrow["checkForm"] == py_val
            and jrow["capCleanVal"] == py_val
        ):
            mismatches.append({"raw": raw, "py": py_val, "srv": srv_val, "js": jrow})
    check(
        isinstance(js_cleaned, list) and len(js_cleaned) == len(samples) and not mismatches,
        f"JS barcode cleaning matches Python capture.clean_values & server.clean_values on all {len(samples)} vectors ({mismatches[:2]})",
    )

    # ---- 6. Room scan uses scanStart when native BarcodeDetector is absent -------------------------------
    indoor_fixture = {
        "levels": [{"id": 1, "name": "Floor 1"}],
        "units": [
            {
                "id": "room_101",
                "lv": 1,
                "n": "Main Office",
                "num": "101",
                "cat": "office",
                "c": [[[31.2356, 30.0443], [31.2358, 30.0443], [31.2358, 30.0445], [31.2356, 30.0445]]],
                "p": [31.2357, 30.0444],
                "r": 4.0,
            }
        ],
    }
    r_room = ajs(
        f"""(async()=>{{
         const savedBD=window.BarcodeDetector;
         try{{delete window.BarcodeDetector}}catch(e){{window.BarcodeDetector=undefined}}
         setGuide({{v:4,items:[],indoor:{json.dumps(indoor_fixture)}}});
         const canNoBD=await scanCan();
         let startCalls=[];
         const origStart=window.scanStart;
         window.scanStart=async function(v,fmts,cb){{
          startCalls.push({{isVideo:v===$('scanVideo'),fmts:fmts}});
          return origStart.apply(this,arguments);
         }};
         window.BIRUNI_SCAN_TEST=()=>'https://photos.biruni-gis.com/r/#u=room_101';
         await openScan();
         await new Promise(r=>setTimeout(r,50));
         const gotRoom=room?room.id:'';
         const sheetHidden=$('scanSheet').classList.contains('hide');
         window.scanStart=origStart;
         delete window.BIRUNI_SCAN_TEST;
         if(savedBD!==undefined)window.BarcodeDetector=savedBD;
         return {{canNoBD,startCalls,gotRoom,sheetHidden}};
        }})()"""
    )
    check(
        isinstance(r_room, dict)
        and r_room["canNoBD"] is True
        and len(r_room["startCalls"]) == 1
        and r_room["startCalls"][0]["isVideo"] is True
        and r_room["startCalls"][0]["fmts"] == ["qr_code"]
        and r_room["gotRoom"] == "room_101"
        and r_room["sheetHidden"] is True,
        f"room scan uses scanStart without native BarcodeDetector and selects scanned room ({r_room})",
    )

    # ---- 7. Worker path: fetch once, SHA-256 verified, {wasm} once, downscaled <= 640px, stops tracks ----
    fake_wasm_bytes = b"\x00asm\x01\x00\x00\x00BIRUNI-TEST-WASM-PAYLOAD"
    fake_wasm_sha = hashlib.sha256(fake_wasm_bytes).hexdigest()
    r_worker = ajs(
        f"""(async()=>{{
         const savedBD=window.BarcodeDetector,savedFetch=window.fetch,savedWorker=window.Worker;
         const savedMD=navigator.mediaDevices;
         try{{delete window.BarcodeDetector}}catch(e){{window.BarcodeDetector=undefined}}
         const wasmBytes=new Uint8Array({list(fake_wasm_bytes)});
         window.SCAN_WASM_SHA={json.dumps(fake_wasm_sha)};
         let fetchCount=0,wasmPostCount=0,imageWidths=[],trackStopped=false,lastHint='',lastTypeBtn='';
         window.fetch=async(url)=>{{
          if(String(url).includes('zxing_reader.wasm')){{
           fetchCount++;
           return {{ok:true,status:200,arrayBuffer:async()=>wasmBytes.slice().buffer}};
          }}
          return savedFetch.apply(this,arguments);
         }};
         class FakeWorker{{
          constructor(url){{this.url=url;this.onmessage=null;this.onerror=null;}}
          postMessage(msg){{
           if(msg&&msg.wasm){{wasmPostCount++;setTimeout(()=>this.onmessage&&this.onmessage({{data:{{ready:true}}}}),0);return;}}
           if(msg&&msg.image){{
            imageWidths.push(msg.image.width);
            setTimeout(()=>{{
             if(this.onmessage)this.onmessage({{data:{{text:'WASM-QR-2026',format:'QRCode'}}}});
            }},15);
           }}
          }}
          terminate(){{}}
         }}
         window.Worker=FakeWorker;
         const fakeCanvas=document.createElement('canvas');
         fakeCanvas.width=1280;fakeCanvas.height=720;
         const fctx=fakeCanvas.getContext('2d');fctx.fillStyle='#fff';fctx.fillRect(0,0,1280,720);
         const makeFakeStream=()=>{{
          let stopped=false;
          const s=fakeCanvas.captureStream(5);
          const t=s.getTracks()[0];
          const origStop=t.stop.bind(t);
          t.stop=()=>{{stopped=true;trackStopped=true;origStop()}};
          return {{s,isStopped:()=>stopped}};
         }};
         const paintTimer=setInterval(()=>{{fctx.fillStyle='#eee';fctx.fillRect(0,0,16,16)}},40);
         const st1=makeFakeStream();
         Object.defineProperty(navigator,'mediaDevices',{{configurable:true,value:{{
          getUserMedia:async()=>st1.s
         }}}});
         try{{
          let got1='',got2='';
          const waitScan=()=>new Promise(res=>{{
           const killer=setTimeout(()=>res('timeout:rs='+$('scanFullVideo').readyState+',w='+$('scanFullVideo').videoWidth+',h='+$('scanFullVideo').videoHeight),4000);
           scanStart(val=>{{clearTimeout(killer);res(val)}});
           setTimeout(()=>{{
            lastHint=$('scanFullHint').textContent;
            lastTypeBtn=$('scanTypeBtn').textContent;
           }},5);
          }});
          got1=await waitScan();
          const st2=makeFakeStream();
          Object.defineProperty(navigator,'mediaDevices',{{configurable:true,value:{{
           getUserMedia:async()=>st2.s
          }}}});
          got2=await waitScan();
          const fullHidden=$('scanFull').classList.contains('hide');
          return {{got1,got2,fetchCount,wasmPostCount,imageWidths,trackStopped,fullHidden,lastHint,lastTypeBtn}};
         }}finally{{
          clearInterval(paintTimer);
          scanStop();
          scanResetWorker();
          scanWasmCache=null;
          delete window.SCAN_WASM_SHA;
          window.fetch=savedFetch;
          window.Worker=savedWorker;
          Object.defineProperty(navigator,'mediaDevices',{{configurable:true,value:savedMD}});
          if(savedBD!==undefined)window.BarcodeDetector=savedBD;
         }}
        }})()"""
    )
    check(
        isinstance(r_worker, dict)
        and r_worker["got1"] == "WASM-QR-2026"
        and r_worker["got2"] == "WASM-QR-2026"
        and r_worker["fetchCount"] == 1
        and r_worker["wasmPostCount"] == 1
        and len(r_worker["imageWidths"]) >= 2
        and all(w == 640 for w in r_worker["imageWidths"])
        and r_worker["trackStopped"] is True
        and r_worker["fullHidden"] is True
        and r_worker["lastHint"] == "Point the camera at the barcode or QR code"
        and r_worker["lastTypeBtn"] == "Type the code instead",
        f"worker fetches wasm once, verifies SHA-256, posts wasm once, downscales 1280->640px, stops tracks ({r_worker})",
    )

    # ---- 8. Hash mismatch & missing wasm show load error and allow typing --------------------------------
    r_mismatch = ajs(
        f"""(async()=>{{
         const savedBD=window.BarcodeDetector,savedFetch=window.fetch;
         try{{delete window.BarcodeDetector}}catch(e){{window.BarcodeDetector=undefined}}
         FORM=[{{name:'asset_tag',label:'Asset tag',type:'barcode',req:true,keep:false}}];
         vals={{}};
         drawForm();
         const wasmBytes=new Uint8Array({list(fake_wasm_bytes)});
         window.SCAN_WASM_SHA='0'.repeat(64);
         scanResetWorker();scanWasmCache=null;
         window.fetch=async(url)=>{{
          if(String(url).includes('zxing_reader.wasm')){{
           return {{ok:true,status:200,arrayBuffer:async()=>wasmBytes.slice().buffer}};
          }}
          return savedFetch.apply(this,arguments);
         }};
         try{{
          const fld=document.querySelector('#form .fld[data-name="asset_tag"]');
          const btn=fld.querySelector('button.scanBtn');
          const inp=fld.querySelector('input.in');
          const errEl=fld.querySelector('.scanErr');
          btn.click();
          await new Promise(r=>setTimeout(r,80));
          const mismatchToast=$('toast').textContent;
          const mismatchErrVisible=!errEl.classList.contains('hide');
          const mismatchErrText=errEl.textContent;
          const fullClosed=$('scanFull').classList.contains('hide');

          // User types code right after hash mismatch
          inp.value='TYPED-AFTER-MISMATCH';
          inp.dispatchEvent(new Event('input',{{bubbles:true}}));
          const errClearedOnType=errEl.classList.contains('hide');
          const ansAfterType=answers();

          // Missing wasm (404) path
          window.SCAN_WASM_SHA={json.dumps(fake_wasm_sha)};
          window.fetch=async(url)=>{{
           if(String(url).includes('zxing_reader.wasm'))return {{ok:false,status:404}};
           return savedFetch.apply(this,arguments);
          }};
          btn.click();
          await new Promise(r=>setTimeout(r,80));
          const missingErrText=errEl.textContent;
          const missingErrVisible=!errEl.classList.contains('hide');
          return {{
           mismatchToast,
           mismatchErrVisible,
           mismatchErrText,
           fullClosed,
           errClearedOnType,
           ansAfterType,
           missingErrText,
           missingErrVisible,
          }};
         }}finally{{
          scanStop();
          scanResetWorker();
          scanWasmCache=null;
          delete window.SCAN_WASM_SHA;
          window.fetch=savedFetch;
          if(savedBD!==undefined)window.BarcodeDetector=savedBD;
         }}
        }})()"""
    )
    want_err = "The code reader could not be loaded - type the code."
    check(
        isinstance(r_mismatch, dict)
        and r_mismatch["mismatchToast"] == want_err
        and r_mismatch["mismatchErrVisible"] is True
        and r_mismatch["mismatchErrText"] == want_err
        and r_mismatch["fullClosed"] is True
        and r_mismatch["errClearedOnType"] is True
        and r_mismatch["ansAfterType"] == {"asset_tag": "TYPED-AFTER-MISMATCH"}
        and r_mismatch["missingErrVisible"] is True
        and r_mismatch["missingErrText"] == want_err,
        f"hash mismatch and 404 show load error, close overlay, and allow typing ({r_mismatch})",
    )

    # ---- 9. Zero CSP violations --------------------------------------------------------------------------
    check(len(csp_errors) == 0, f"zero CSP violations across all barcode scanner tests ({csp_errors})")

finally:
    shutil.rmtree(work, ignore_errors=True)

print(f"\nSummary: {len(failures)} failure(s)", flush=True)
sys.exit(1 if failures else 0)
