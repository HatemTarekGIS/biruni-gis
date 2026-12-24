// Runs the script of a sales page with a stand-in for the map and the document, and says what it did.
const fs = require('fs');
const html = fs.readFileSync(process.argv[2], 'utf8');
const data = html.match(/<script type="application\/json" id="biruni-data">([\s\S]*?)<\/script>/)[1];
const code = html.slice(html.lastIndexOf('<script>') + 8, html.lastIndexOf('</script>'));
const ask = JSON.parse(process.argv[3] || '{}');
const els = {};
function el(id) {
  if (!els[id]) els[id] = { id, value: '', style: {}, textContent: id === 'biruni-data' ? data : '', innerHTML: '',
    querySelectorAll: () => [], click() {}, classList: { add() {}, remove() {} } };
  return els[id];
}
const store = Object.assign({}, ask.store || {});
let downloaded = null;
global.window = { localStorage: { getItem: k => store[k] || null, setItem: (k, v) => { store[k] = v; },
  removeItem: k => { delete store[k]; } }, addEventListener() {}, confirm: () => true };
global.document = { getElementById: el, title: '', body: { appendChild() {} },
  createElement: () => ({ click() {}, remove() {} }) };
global.Blob = function (parts) { downloaded = parts.join(''); };
global.URL = { createObjectURL: () => '', revokeObjectURL() {} };
global.setTimeout = () => 0;
global.FileReader = function () { this.readAsText = f => { this.result = f.text; this.onload(); }; };
const onMap = new Set();
const any = () => new Proxy(function () {}, { get: (t, k) => k === Symbol.toPrimitive ? () => '' : any(),
  apply: () => any() });
const L = {
  map: () => ({ attributionControl: { setPrefix() {} }, on() {}, removeControl() {}, getZoom: () => 17,
    getContainer: () => el('map'), fitBounds() {}, setView() {} }),
  control: Object.assign(() => ({ addTo() { return this; } }),
    { zoom: () => any(), layers: () => any(), scale: () => any() }),
  tileLayer: () => ({ on() {}, addTo() {} }),
  geoJSON: () => ({ on() {}, bindTooltip() {}, setStyle() {}, getBounds: () => ({}) }),
  featureGroup: () => ({ addTo() { return this; }, hasLayer: l => onMap.has(l), addLayer: l => onMap.add(l),
    removeLayer: l => onMap.delete(l) }),
  latLngBounds: () => ({ extend() {}, getNorthEast: () => ({ equals: () => false }), getSouthWest: () => ({}) }),
  DomUtil: { create: () => ({}) },
};
new Function('L', code)(L);
if (ask.find) { el('q').value = ask.find; el('go').onclick(); }
if (ask.open) el('fileIn').onchange.call({ files: [{ size: 10, text: ask.open }], value: '' });
if (el('dJson').onclick) el('dJson').onclick();
console.log(JSON.stringify({ drawn: onMap.size, card: el('card').innerHTML, msg: el('msg').textContent,
  json: downloaded && JSON.parse(downloaded), store }));
