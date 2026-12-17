"""Offscreen regression checks. All inputs are local fixtures."""
import datetime
import json
import shutil
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node") or r"C:\Program Files\nodejs\node.exe"
BASE = ROOT / "app/plugins/biruni"
sys.path[:0] = [str(BASE.parent), str(ROOT / "app/python")]
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp()
from qgis.core import QgsApplication, QgsVectorLayer
app = QgsApplication([], True)
app.initQgis()
from biruni.dashboard import accounts, cards, data, dock, ext_accounts, ext_sound, seals, server
from biruni.mapservice import ogc, core
from biruni.portal import core as portal
from biruni.share import columns, sales_map
from biruni.seal import ed25519 as ed
from biruni.algorithms.export_photos import resolve_path
from biruni.phone_hub import server as phone

cards._TEST_SEED[:] = [bytes(range(32))]
seals._PATH[:] = [os.path.join(tempfile.mkdtemp(), "seals.sqlite")]


def src(name):
    return (BASE / (name + ".py")).read_text(encoding="utf8")


class Hardening(unittest.TestCase):
    def test_bridge(self):
        put = src("dashboard/host").split("function put", 1)[1].split("async function onOffer")[0]
        part = src("dashboard/page").split("case 'part':")[1].split("break}")[0]
        js = """const PART=48000,S={},chunks=[];let result;
function put""" + put + """
function onMessage(m){switch(m.t){case 'part':""" + part + """break}
default:result=m}}
const msg={t:'data',v:'x'.repeat(300000)};
put({readyState:'open',send:s=>chunks.push(JSON.parse(s))},msg);
for(const legacy of [false,true]){result=null;
 for(const p of chunks.reverse())onMessage(legacy?{...p,d:undefined,s:p.d}:p);
 if(result?.v!==msg.v)throw Error('incomplete')}
for(const [n,i] of [[65,0],[1,-1],[1,1],[2,0.5]])onMessage({t:'part',id:'bad',n,i,d:'x'});
if(S.parts.bad)throw Error('bad bounds')"""
        subprocess.run([NODE, "-e", js], check=True)

    def test_inflate(self):
        for name, limit, end in [("dashboard/ext_link", 20971520, "/* ed25519"),
                                 ("living_paper/page", 131072, "function unpackMap")]:
            script = src(name)
            start = script.index("function inflateRaw")
            js = script[start:script.index(end, start)]
            if name.startswith("living"):
                js = "async " + js
            js += """
const z=require('zlib'),window={};
(async()=>{for(const fn of typeof inflate==='function'?[inflateRaw,inflate]:[inflateRaw]){
 const test=async n=>await fn(z.deflateRawSync(Buffer.alloc(n)));
 if((await test(100)).length!==100)throw Error('short');
 let rejected=false;try{await test(LIMIT+1)}catch(e){rejected=true}
 if(!rejected)throw Error('unbounded')}})()
""".replace("LIMIT", str(limit))
            with self.subTest(name=name):
                subprocess.run([NODE, "-e", js], check=True)

    def test_json(self):
        st = {"dash":"demo","value":42}
        sig = seals.crypto.sign(cards.seed(), seals.crypto.canonical(st)).hex()
        obj = dict(statement=st, sig=sig, pub=cards.public_hex())
        r = dock.check_seal_text(json.dumps(obj))
        self.assertTrue(r["ok"] and r["by_me"] and r["fingerprint"])
        foreign = bytes([37])*32
        obj["pub"] = seals.crypto.public_key(foreign).hex()
        obj["sig"] = seals.crypto.sign(foreign, seals.crypto.canonical(st)).hex()
        r = dock.check_seal_text(json.dumps(obj))
        self.assertTrue(r["ok"] and not r["by_me"])
        st["value"] = 43
        self.assertFalse(dock.check_seal_text(json.dumps(obj))["ok"])

    def test_addresses(self):
        self.assertFalse(getattr(server.LanServer.__init__, "_stable", False))
        with patch.object(accounts.model, "_entries", return_value={}) as entries, patch.object(accounts, "stable") as keep:
            self.assertEqual(accounts.address("lan", lambda: "fresh"), "fresh")
            accounts.finish_address("lan", "fresh")
            keep.assert_not_called()
            self.assertEqual(accounts.address("lan", lambda: "next"), "next")
            entries.side_effect = lambda project, key: {"p":{"url":"https://localhost/d/next/#p=p"}} if key=="papers" else {}
            accounts.finish_address("lan", "next")
            self.assertEqual(keep.call_args.args[1](), "next")
            keep.return_value = "next"
            self.assertEqual(accounts.address("lan", lambda: "different"), "next")

    def test_login(self):
        with patch.object(accounts, "hash_password") as h:
            for i in range(11):
                with self.assertRaises(accounts.AccountError) as e:
                    accounts.login("test", str(i), "x", now=100)
            self.assertEqual(h.call_count, 10)
            self.assertEqual(e.exception.why, "slow down")

    def test_k(self):
        w = dict(id="a", type="bar", source="s", group={"field":"g"}, measure={"op":"avg","field":"n"})
        c = data.Computer(dict(k_min=2, widgets=[w]))
        c._rows["s"] = data.Rows([1,2], {"n":[1,None],"g":["rare","rare"]})
        c.selection = lambda *a, **kw: [0,1]
        self.assertNotIn("rare", json.dumps(c.compute()))
        self.assertEqual(c.explain("a","rare").get("count",0),0)
        self.assertTrue(c.table("s",{},[0,1],2,set()).get("hidden"))
        c.edit_log = [{"who":"rare"}]
        self.assertEqual(c.feed(None), [])
        for op in ("avg", "sum"):
            self.assertEqual(c.measure("s", {"op":op, "field":"n"}, [0,1]), (1,1))

    def test_map_privacy(self):
        from biruni.dashboard import mapdata
        w = dict(id="map", type="map", options={"layers":[dict(source="s", label="g", popup=["g"],
                 style=dict(kind="categories",field="g"))]})
        c = data.Computer(dict(k_min=2, widgets=[w], sources={"s":{}}))
        c._rows["s"] = data.Rows([1,2,3], {"g":["safe","safe","rare"]})
        c.selection = lambda *a, **kw: [0,1,2]
        layer = QgsVectorLayer("Point?field=g:string","test","memory")
        c.layer = lambda sid: layer
        c._geo = Mock()
        c._geo.get.return_value = {i: ({"type":"Point","coordinates":[i,i]}, [i]*4) for i in [1,2,3]}
        result = mapdata.compute(c,w,None,{},2,set())
        self.assertNotIn("rare",json.dumps(result))
        self.assertEqual(result["total"],2)
        w["options"]["layers"][0]["style"]["kind"] = "layer"
        renderer = object.__new__(mapdata.Renderer)
        renderer.ctx = None
        renderer.ren = Mock()
        renderer.ren.usedAttributes.side_effect = RuntimeError
        with patch.object(mapdata, "Renderer", return_value=renderer):
            result = mapdata.compute(c,w,None,{},0,set())
            self.assertTrue(result["layers"][0]["hidden"])
            self.assertEqual(result["total"],0)

    def test_sound(self):
        s = Mock(card={"id":"guest"}, _sound_asks=[])
        ext_sound.sound_token(None,s,{})
        self.assertEqual(s._out.call_args.args[0]["t"],"error")

    def test_limits(self):
        for name,limit in [("dashboard/ext_link",20*1024*1024),("living_paper/page",131072)]:
            with self.subTest(name=name):
                t=src(name)
                self.assertNotIn("new Response(s",t[t.index("function inflate"):t.index("function inflate")+6000])
                self.assertIn(str(limit),t)
        self.assertNotIn("if(ok)bar('ok'",src("dashboard/ext_link"))

    def test_files(self):
        with tempfile.TemporaryDirectory() as folder:
            ogc._write(folder,"index.html",["<tag>"])
            self.assertNotIn("<",Path(folder,"index.html").read_text())
    def test_paths(self):
        with tempfile.TemporaryDirectory() as folder:
            p=Path(folder,"data.jpg")
            p.write_bytes(b"x")
            root=Path(folder,"child")
            root.mkdir()
            with self.subTest("photo"):
                self.assertIsNone(resolve_path(str(p),[str(root)]))
            with self.subTest("service"), self.assertRaises(ValueError):
                core._read(str(root),"../data.jpg")
            m=dict(id="i",file=dict(path="../data.jpg",enc=False,sha256=portal.C.sha256_hex(b"x")))
            with self.subTest("portal"), self.assertRaises(portal.PortalError):
                portal.open_item(str(root),{"items":[{"m":json.dumps(m)}]},"i",None)
    def test_signature_first(self):
        man=dict(signer=dict(pub="00"*32),files={"item":{}})
        with patch.object(core,"_read",side_effect=[json.dumps(man).encode(),b"AA==",b"x"]) as read, patch.object(core,"public_hex",return_value=""):
            self.assertFalse(core.verify("fixture")["ok"])
            self.assertEqual(read.call_count,2)
    def test_order(self):
        identity=b"\x01"+bytes(31)
        self.assertFalse(ed.verify(identity,identity+bytes(32),b""))
        self.assertIsNone(ed._decode(identity))
        self.assertIsNone(ed._decode(bytes(32)))
        t = src("seal/page")
        js = t[t.index("const P=2n"):t.index("/* the seal after")]
        js += """
const i=new Uint8Array(32);i[0]=1;
if(pdec(i)||pdec(new Uint8Array(32))||!pdec(penc(G)))throw Error('bad point check')
"""
        subprocess.run([NODE, "-e", js], check=True)
    def test_labels(self):
        layer=QgsVectorLayer("Point?field=name:string","test","memory")
        for text in ["@user_full_name","@project_title","env('HOME')"]:
            with self.subTest(text=text):
                self.assertFalse(columns.expression_allowed(text,layer,{"name"}))
        self.assertFalse(columns.labels_allowed(Mock(),set()))
    def test_rules(self):
        from qgis.core import QgsPalLayerSettings, QgsRuleBasedLabeling
        layer = QgsVectorLayer("Point?field=name:string&field=private:string", "test", "memory")
        root = QgsRuleBasedLabeling.Rule(None)
        st = QgsPalLayerSettings()
        st.fieldName = "private"
        root.appendChild(QgsRuleBasedLabeling.Rule(st))
        layer.setLabeling(QgsRuleBasedLabeling(root))
        layer.setLabelsEnabled(True)
        self.assertFalse(columns.labels_allowed(layer, {"name"}))
        self.assertTrue(columns.labels_allowed(layer, {"name", "private"}))

    def test_excel(self):
        from biruni import timesheet, activity_report
        from biruni.algorithms import map_index, parcel_atlas
        from openpyxl import load_workbook
        with tempfile.TemporaryDirectory() as folder:
            p = str(Path(folder, "data.xlsx"))
            def sheet():
                return load_workbook(p).active
            timesheet.write_timesheet(p, "=1+1", [(datetime.date.today(), 30, 30, "@x")], rate=2)
            ws = sheet()
            self.assertEqual(ws["B3"].data_type, "s")
            self.assertEqual(ws["B7"].data_type, "n")
            self.assertTrue(any(c.data_type == "f" for c in ws["D"]))
            activity_report.write_report(p, "=2+2", [], [], [])
            self.assertEqual(sheet()["A2"].data_type, "s")
            rows = [dict(letter="A", name=x+"text") for x in "=+-@\t\r"]
            map_index.write_xlsx(p, rows, False, False, False)
            self.assertTrue(all(c.data_type == "s" and c.quotePrefix for c in sheet()["A"][2:]))
            parcel_atlas.ParcelAtlas._write_excel(p, [dict(pid="=3", owner="=4", parcel_m2=2,
                    taken_m2=1, crossed_m=1, chainage_m=2)], 1, 1)
            ws = sheet()
            self.assertEqual([ws[k].data_type for k in ("B2","C2","D2","D4")], ["s","s","n","f"])
    def test_maps(self):
        self.assertNotIn('lang=lang())))',src("map_studio/tools_ui").split("def topographic")[1].split("def ")[0])
        self.assertIn('dir="',src("map_studio/products").split("def swipe_page")[1])
    def test_deadline(self):
        h=server.SessionHub()
        sid=h.open("bridge","127.0.0.1")
        with patch.object(server.time,"monotonic",return_value=h.sessions[sid].seen+20):
            self.assertNotIn(sid,h.drain()[1])          # somebody is typing a password
            for _ in range(server.MAX_SESSIONS-1): h.open("bridge","127.0.0.1")
            self.assertIsNotNone(h.open("bridge","127.0.0.1"))    # full: the one that never signed in gives way
            self.assertIn(sid,h.drain()[1])
            self.assertIsNone(h.open("bridge","127.0.0.1"))
        sid=h.open("bridge","127.0.0.1") or next(iter(h.sessions))
        with patch.object(server.time,"monotonic",return_value=h.sessions[sid].created+server.SIGN_IN+1):
            h.sessions[sid].seen=server.time.monotonic()
            self.assertIn(sid,h.drain()[1])
    def test_handler(self):
        from io import BytesIO
        h = server.SessionHub()
        with patch.object(server, "ExclusiveServer") as factory, patch.object(server.ssl, "SSLContext"), \
                patch.object(server.threading, "Thread"), patch("biruni.gps.browser.ensure_certificate", return_value=("a","b")), \
                patch("biruni.gps.browser.cert_fingerprint"), patch.object(accounts, "address", return_value="abc"):
            server.LanServer(h, bytes, "")
        handler = factory.call_args.args[1]
        req = object.__new__(handler)
        req.client_address = ("127.0.0.1", 1)
        req._send = Mock()
        req.path = "/d/abc/m"
        req.headers = {"Host":"localhost", "Origin":"https://other.invalid"}
        req.rfile = BytesIO()
        req.do_POST()
        req._send.assert_called_with(403)
        a, b = [h.open("bridge", "127.0.0.1") for _ in range(2)]
        for _ in range(server.RATE_N):
            self.assertTrue(req._rate(a, "post"))
        self.assertFalse(req._rate(a, "post"))
        self.assertTrue(req._rate(b, "post"))
        req.path = "/d/abc/ev?s=" + a
        with patch.object(h, "take", return_value=None):
            for _ in range(server.RATE_N+1):
                req.do_GET()
            self.assertEqual(req._send.call_args.args[0], 429)

    def test_transport(self):
        self.assertIn("revoked",src("dashboard/ext_mesh"))
        self.assertIn("parent",src("dashboard/cards"))
    def test_key(self):
        t=src("portal/page")
        self.assertNotIn("sessionStorage.setItem",t)
        self.assertNotIn("S.me.priv",t)
    def test_phone(self):
        self.assertNotIn("secret",str(phone.clean_features([dict(id=next(iter(phone.FEATURES)),on=True,link={"url":"https://example.org/#k=secret"})])))
        self.assertNotIn("d.start()",src("phone_hub/dock"))
    def test_imports(self):
        with patch.object(sales_map,"parse_status_file",return_value=({"map_id":"b"},[],[])):
            with self.assertRaisesRegex(ValueError,"another sales map"):
                sales_map.import_sales_status(Mock(), "fixture", "no", "status", expected_map_id="a")
        self.assertIn("preferCanvas: true",src("share/sales_map"))
        self.assertIn("index < 1000",src("share/sales_map"))

    def test_review(self):
        from biruni.share import review
        from qgis.core import QgsProject
        project = QgsProject()
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "comment.json")
            def submit(rid, author, text, x):
                data = dict(format="biruni-review", version=1, review_id=rid, author=author,
                            comments=[dict(id="sample", text=text, geometry=dict(type="Point", coordinates=[x,1]))])
                path.write_text(json.dumps(data), encoding="utf8")
                return review.import_reviews([str(path)], project)
            first = submit("one","A","original",1)
            self.assertEqual(first.new, 1)
            for rid, author in [("one","B"),("two","A")]:
                r = submit(rid,author,"changed",2)
                self.assertEqual(r.updated,0)
                f = next(r.layer.getFeatures())
                self.assertEqual((f["text"], f.geometry().asPoint().x()), ("original",1))

    def test_script_json(self):
        from biruni import safe_files
        from biruni.mapservice import viewer
        from biruni.share import webmap
        from qgis.core import QgsFeature, QgsGeometry, QgsPointXY

        evil = "<!--<script>alert(1)</script>"
        enc = safe_files.json_for_script({"v": evil})
        self.assertNotIn("<", enc)
        self.assertEqual(json.loads(enc)["v"], evil)

        layer = QgsVectorLayer("Point?crs=EPSG:4326&field=note:string", "L", "memory")
        feat = QgsFeature(layer.fields())
        feat.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(31.2, 30.0)))
        feat.setAttributes([evil])
        layer.dataProvider().addFeatures([feat])
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder, "map.html")
            webmap.export_web_map([layer], str(out), title=evil, basemap="none")
            html_text = out.read_text(encoding="utf-8")
            marker = '<script type="application/json" id="biruni-data">'
            start = html_text.index(marker) + len(marker)
            next_script = html_text.index("<script>", start)
            block = html_text[start:next_script]
            self.assertEqual(block.count("</script>"), 1)
            payload_text = block[:block.index("</script>")]
            self.assertNotIn("<", payload_text)
            parsed = json.loads(payload_text)
            self.assertEqual(parsed["title"], evil)
            self.assertEqual(parsed["layers"][0]["geojson"]["features"][0]["properties"]["v"][0], evil)

            vout = Path(folder, "viewer.html")
            viewer.write(str(vout), evil, evil, [], {})
            vhtml = vout.read_text(encoding="utf-8")
            vstart = vhtml.index("const D = ") + len("const D = ")
            vend = vhtml.index(", T = D.text", vstart)
            vjson = vhtml[vstart:vend]
            self.assertNotIn("<", vjson)
            self.assertEqual(json.loads(vjson)["title"], evil)


if __name__ == "__main__":
    unittest.main()
