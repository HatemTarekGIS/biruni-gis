'use strict';
// Test page: the API key comes in the link after '#k=', it is not kept here.
const $ = id => document.getElementById(id), API = 'https://www.googleapis.com/drive/v3/files/';
const FILES = [
  ['ملف صغير (0.3 ميجابايت)', '15ZX5b8HMmfy5Yg23WDwhVUzoiRU3TNS-', '1e51105e373799b340c4ccf7b77ad53d5af2d1b8678a63f45773e6d1a858d199'],
  ['ملف كبير (6.5 ميجابايت)', '1d8d14vEqW3lrIMYkdWXS93V0LLsg6f1V', '50b174eb063de33333b2c757c77b0cd6ac750caee21555bb2f8fa340c6e69868']];
const key = (/[#&]k=([\w-]{20,60})/.exec(location.hash) || [])[1] || '';
function row(ok, title, text) {
  const li = document.createElement('li'), b = document.createElement('b'), d = document.createElement('bdi');
  li.className = ok ? 'ok' : 'bad'; b.textContent = (ok ? 'نجح: ' : 'لم ينجح: ') + title; d.dir = 'ltr'; d.textContent = text;
  li.append(b, d); $('o').append(li);
}
const get = (id, q, o) => fetch(API + id + '?' + q + '&key=' + key, Object.assign({cache: 'no-store', credentials: 'omit'}, o));
async function step(title, f) {
  const t = performance.now();
  try { const [ok, s] = await f(); row(ok, title, s + ' · ' + ((performance.now() - t) / 1000).toFixed(1) + ' s'); } catch (e) { row(false, title, String(e)); }
}
async function run() {
  $('b').disabled = true; $('o').textContent = ''; $('end').hidden = true;
  if (!key) row(false, 'الرابط ناقص', 'no key in the link');
  else {
    for (const [title, id, hash] of FILES) await step(title, async () => {
      const r = await get(id, 'alt=media'), b = await r.arrayBuffer();
      const h = [...new Uint8Array(await crypto.subtle.digest('SHA-256', b))].map(x => x.toString(16).padStart(2, '0')).join('');
      return [h === hash, 'HTTP ' + r.status + ' · ' + b.byteLength + ' bytes'];
    });
    await step('قراءة جزء من الملف', async () => {
      const r = await get(FILES[1][1], 'alt=media', {headers: {Range: 'bytes=0-99999'}}), n = (await r.arrayBuffer()).byteLength;
      return [r.status === 206 && n === 100000, 'HTTP ' + r.status + ' · ' + n + ' bytes'];
    });
    await step('معرفة رقم النسخة', async () => {
      const r = await get(FILES[0][1], 'fields=headRevisionId,size'), j = await r.json();
      return [!!j.headRevisionId, 'HTTP ' + r.status];
    });
  }
  $('end').textContent = 'انتهى الاختبار. أرسل صورة لهذه الشاشة.'; $('end').hidden = false;
  row(true, 'الجهاز', navigator.userAgent); $('b').disabled = false;
}
$('b').addEventListener('click', run);
