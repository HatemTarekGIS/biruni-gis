"""https://photos.biruni-gis.com/p/drive/ - where Google's sign-in (and the Drive helper's folder choice) come back
for Biruni's Android app (android/, DriveAuth.kt).

Normally the browser hands this address straight to the app (Auth Tab result or verified App Link) and this page
never shows. When a browser keeps it instead, the page offers one button, "Return to Biruni", an intent:// link to the
app carrying the same answer. The page never sends the token anywhere (no network at all), keeps only the expected
keys, and wipes the address from the browser's history before anything else is shown.
"""
import json

TEXTS = {
    "en": {"back": "Return to Biruni",
           "body": "One more step: return to the Biruni app to finish linking Google Drive.",
           "none": "This page only returns you to the Biruni app after you link Google Drive. Open the Biruni app instead."},
    "ar": {"back": "العودة إلى بيروني",
           "body": "بقيت خطوة واحدة: عُد إلى تطبيق بيروني لإتمام ربط Google Drive.",
           "none": "هذه الصفحة تعيدك إلى تطبيق بيروني بعد ربط Google Drive فقط. افتح تطبيق بيروني."},
    "es": {"back": "Volver a Biruni",
           "body": "Un paso más: vuelva a la app Biruni para terminar de vincular Google Drive.",
           "none": "Esta página solo le devuelve a la app Biruni después de vincular Google Drive. Abra la app Biruni."},
    "pt_BR": {"back": "Voltar ao Biruni",
              "body": "Só mais um passo: volte ao app Biruni para concluir a vinculação do Google Drive.",
              "none": "Esta página só leva de volta ao app Biruni depois de vincular o Google Drive. Abra o app Biruni."},
    "fr": {"back": "Revenir à Biruni",
           "body": "Encore une étape : revenez à l'application Biruni pour terminer la liaison de Google Drive.",
           "none": "Cette page ne sert qu'à revenir à l'application Biruni après la liaison de Google Drive. "
                   "Ouvrez plutôt l'application Biruni."},
    "tr": {"back": "Biruni'ye dön",
           "body": "Bir adım kaldı: Google Drive bağlantısını tamamlamak için Biruni uygulamasına dönün.",
           "none": "Bu sayfa yalnızca Google Drive bağlandıktan sonra sizi Biruni uygulamasına döndürür. "
                   "Bunun yerine Biruni uygulamasını açın."},
    "fa": {"back": "بازگشت به Biruni",
           "body": "یک قدم مانده: برای کامل شدن اتصال Google Drive به برنامهٔ Biruni برگردید.",
           "none": "این صفحه فقط پس از اتصال Google Drive شما را به برنامهٔ Biruni برمی‌گرداند. برنامهٔ Biruni را باز کنید."},
}

APP_PACKAGE = "com.biruni_gis.field"

PAGE = r"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex">
<meta name="referrer" content="no-referrer"><meta name="color-scheme" content="light dark"><title>Biruni GIS</title>
<style>
:root{--bg:#F4F6F8;--card:#FFFFFF;--text:#14181D;--dim:#5F6B76;--line:#E1E6EB;--accent:#0F766E;--ink:#FFFFFF}
@media (prefers-color-scheme:dark){:root{--bg:#0E1114;--card:#171B20;--text:#E8ECEF;--dim:#97A3AE;--line:#262C33;
 --accent:#2CC5B4;--ink:#05201C}}
html,body{margin:0;background:var(--bg);color:var(--text)}
body{font:17px/1.55 system-ui,-apple-system,"Segoe UI",Roboto,"Noto Sans Arabic",Tahoma,sans-serif;display:grid;
 place-items:center;min-height:100vh;padding:20px;box-sizing:border-box}
.card{background:var(--card);border:1px solid var(--line);border-radius:24px;padding:28px 24px;max-width:380px;width:100%;
 text-align:center}
p{margin:0 0 20px;color:var(--dim)}
a.btn{display:block;padding:14px 16px;border-radius:14px;background:var(--accent);color:var(--ink);font-weight:600;
 text-decoration:none}
.hide{display:none}
</style></head><body><div class="card"><p id="m"></p><a class="btn hide" id="back" href="#"></a></div><script>
const ALL=__TEXTS__,PKG='__PKG__';
let lang='en';try{lang=localStorage.getItem('biruni-lang')||''}catch(e){}
if(!ALL[lang]){const b=(navigator.language||'en').replace('-','_');lang=ALL[b]?b:(Object.keys(ALL).find(k=>k.split('_')[0]===b.split('_')[0])||'en')}
const T=ALL[lang];document.documentElement.lang=lang.replace('_','-');
document.documentElement.dir=(lang==='ar'||lang==='fa')?'rtl':'ltr';
const raw=(location.hash.slice(1)||location.search.slice(1)).slice(0,8193);
try{history.replaceState(null,'',location.pathname)}catch(e){}   /* the answer leaves the address bar and history */
const KEYS=['access_token','token_type','expires_in','scope','state','error','folder','name'];
let q=null;if(raw.length<=8192){const h=new URLSearchParams(raw),parts=[];let dup=false;
 for(const k of KEYS){const v=h.getAll(k);if(v.length>1)dup=true;if(v.length===1)parts.push(k+'='+encodeURIComponent(v[0]))}
 const st=h.get('state')||'';
 if(!dup&&/^[0-9a-f]{32}$/.test(st)&&(h.has('access_token')||h.has('folder')||h.has('error')))q=parts.join('&')}
const m=document.getElementById('m'),b=document.getElementById('back');
if(q){m.textContent=T.body;b.textContent=T.back;b.classList.remove('hide');
 b.href='intent://photos.biruni-gis.com/p/drive/?'+q+'#Intent;scheme=https;package='+PKG+
  ';S.browser_fallback_url='+encodeURIComponent('https://photos.biruni-gis.com/p/')+';end'}
else m.textContent=T.none;
</script></body></html>"""


def return_page():
    return (PAGE.replace("__TEXTS__", json.dumps(TEXTS, ensure_ascii=False).replace("</", "<\\/"))
            .replace("__PKG__", APP_PACKAGE))
