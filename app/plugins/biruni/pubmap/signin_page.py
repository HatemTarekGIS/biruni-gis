"""The page https://drive.biruni-gis.com/desktop/: signs Biruni on a computer in to Google Drive.

Biruni opens it as  <page>#port=<its port>&state=<32 hex digits>&lang=<language>.  The page asks Google for
drive.file (only the files Biruni itself makes) with the project's web client, so no client secret exists anywhere, and
sends the answer to http://127.0.0.1:<port>/ in the body of one form. It can send it nowhere else: its policy allows
no other address, and it keeps nothing. A link made by a stranger therefore brings the permission to the reader's own
computer, where nothing listens.
Published from the biruni-drive repository (scripts/build_bridge_page.py writes it to <out>-drive-helper/desktop/).
"""
import base64
import hashlib
import json
import os

from ..field_photos.drive_page import CLIENT_ID, SCOPE
from ..i18n import LANGUAGES, load_strings

GSI = os.environ.get("BIRUNI_PUBMAP_GSI") or "https://accounts.google.com/gsi/client"

_HTML = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="referrer" content="no-referrer"><meta name="robots" content="noindex">
<title>Biruni GIS · Google Drive</title>
<style>
:root{color-scheme:light dark;--bg:#f4eddd;--card:#fffaf0;--ink:#1f2933;--dim:#52606d;--line:#ddd0b3;--teal:#0e7c74;--on:#fff}
@media(prefers-color-scheme:dark){:root{--bg:#14171b;--card:#1c2025;--ink:#e8eaed;--dim:#a3adb8;--line:#333a42;--teal:#2cc5b4;--on:#0c1513}}
body{margin:0;min-height:100vh;display:grid;place-items:center;background:var(--bg);color:var(--ink);
 font:16px/1.6 "Segoe UI",system-ui,Roboto,"Noto Sans Arabic",Arial,sans-serif}
main{box-sizing:border-box;width:min(460px,calc(100vw - 32px));padding:28px;background:var(--card);
 border:1px solid var(--line);border-radius:14px}
.b{color:var(--teal);font-weight:600;font-size:14px}
h1{font-size:21px;line-height:1.35;margin:4px 0 12px}p{margin:0 0 12px}.d{color:var(--dim);font-size:14px}
button{width:100%;min-height:46px;margin:8px 0 12px;border:0;border-radius:10px;background:var(--teal);color:var(--on);
 font:inherit;font-weight:600;cursor:pointer}
button:disabled{opacity:.5;cursor:default}button:focus-visible{outline:3px solid var(--dim);outline-offset:2px}
#m:empty{display:none}[hidden]{display:none}
</style></head><body><main>
<div class="b" dir="ltr">Biruni GIS</div><h1 id="t"></h1><p id="w"></p>
<button id="go" type="button" disabled></button><p id="m" role="status"></p><p class="d" id="n"></p></main>
<script>
const CID='__CID__',SCOPE='__SCOPE__',GSI='__GSI__',TX=__TX__;
const $=i=>document.getElementById(i),h=new URLSearchParams(location.hash.slice(1));
const port=+h.get('port'),state=h.get('state')||'',lang=(h.get('lang')||'').split('_')[0],X=TX[lang]||TX.en;
const good=Number.isInteger(port)&&port>=1024&&port<=65535&&/^[0-9a-f]{32}$/.test(state);
try{history.replaceState(null,'',location.pathname)}catch(e){}
document.documentElement.lang=TX[lang]?lang:'en';
document.documentElement.dir=/^(ar|fa)/.test(lang)?'rtl':'ltr';
$('t').textContent=X.title;$('go').textContent=X.go;
let tc=null,busy=false,sent=false;
function back(fields){if(sent)return;sent=true;$('go').disabled=true;
 const f=document.createElement('form');f.method='post';f.action='http://127.0.0.1:'+port+'/';f.hidden=true;
 for(const [k,v] of Object.entries({state,...fields})){const i=document.createElement('input');i.type='hidden';
  i.name=k;i.value=String(v);f.appendChild(i)}
 document.body.appendChild(f);f.submit()}
function again(text){busy=false;$('go').disabled=false;$('m').textContent=text}
function token(r){
 if(!r||r.error){if(r&&r.error==='access_denied')back({error:'denied'});else again(X.err);return}
 if(!google.accounts.oauth2.hasGrantedAllScopes(r,SCOPE)){back({error:'scope'});return}
 back({token:r.access_token,seconds:+r.expires_in||3600})}
function popup(e){const t=e&&e.type;again(t==='popup_failed_to_open'?X.blocked:t==='popup_closed'?X.closed:X.err)}
if(!good){$('w').textContent=X.alone;$('go').hidden=true}
else{$('w').textContent=X.what;$('n').textContent=X.note;
 $('go').onclick=()=>{if(!tc||busy||sent)return;busy=true;$('go').disabled=true;$('m').textContent='';
  try{tc.requestAccessToken({prompt:''})}catch(e){again(X.err)}};
 const s=document.createElement('script');s.src=GSI;s.async=true;s.onerror=()=>{$('m').textContent=X.load};
 s.onload=()=>{try{tc=google.accounts.oauth2.initTokenClient({client_id:CID,scope:SCOPE,callback:token,
   error_callback:popup});$('go').disabled=false;$('go').focus()}catch(e){$('m').textContent=X.load}};
 document.head.appendChild(s)}
</script></body></html>
"""


def _texts(tr):
    """tr: the translation into one language."""
    return {
        "title": tr("Sign in to publish your map"),
        "what": tr("Biruni puts the map in your own Google Drive. It can see only the files it makes itself, nothing "
                   "else in your Drive."),
        "go": tr("Continue with Google"),
        "note": tr("The permission goes to Biruni on this computer only and ends within an hour. On Google's page, tick "
                   "the box about Google Drive files."),
        "alone": tr("This page opens from Biruni GIS on a computer. In Biruni, choose Publish My Map."),
        "blocked": tr("The browser blocked Google's window. Allow pop-up windows for this page, then try again."),
        "closed": tr("Google's window was closed before the end. Try again."),
        "err": tr("Google did not complete the sign-in. Try again."),
        "load": tr("Google's sign-in did not load. Check the internet, then start again from Biruni."),
    }


def texts():
    """{language: {key: text}} of all the interface's languages."""
    out = {}
    for code, _name in LANGUAGES:
        lang = code.split("_")[0]
        table = {} if lang == "en" else load_strings(code)
        out[lang] = _texts(lambda text, t=table: t.get(text, text))
    return out


def page():
    html = (_HTML.replace("__CID__", CLIENT_ID).replace("__SCOPE__", SCOPE).replace("__GSI__", GSI)
            .replace("__TX__", json.dumps(texts(), ensure_ascii=False, sort_keys=True).replace("<", "\\u003c")))

    def sha(tag):
        body = html.split(f"<{tag}>", 1)[1].split(f"</{tag}>", 1)[0]
        return "'sha256-" + base64.b64encode(hashlib.sha256(body.encode("utf-8")).digest()).decode() + "'"

    folder = GSI.rsplit("/", 1)[0] + "/"
    csp = "; ".join(["default-src 'none'", f"script-src {sha('script')} {GSI}", f"style-src {sha('style')} {folder}",
                     f"connect-src {folder}", f"frame-src {folder}", "img-src 'none'", "base-uri 'none'",
                     "form-action http://127.0.0.1:*"])
    return html.replace('<meta charset="utf-8">',
                        f'<meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="{csp}">', 1)
