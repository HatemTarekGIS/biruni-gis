"""Phone page module: the always-visible strip of unsent items and the saved-file export with its set manifest.

Seam only for now (package P0): xpStrip is called from count() behind a typeof check and does nothing; the strip, the
export and the manifest arrive with the export package. What is real already is the office's capability flag xm:1:
setXmCap(on) remembers it per link (the way setWkCap does), xmCap() tells whether this link's office said it. A page
sends a manifest only to an office that did.
"""

CSS = ""

HTML = ""

JS = r"""/* ---- export strip and set manifest (see page_export.py) ---- */
let XM_CAP=false;
function setXmCap(on){if(on){XM_CAP=true;if(ROOM)keep('biruni-xm-'+ROOM,'1')}}   /* the office advertised xm:1 (export manifests) */
function xmCap(){return XM_CAP||(!!ROOM&&kept('biruni-xm-'+ROOM)==='1')}
function xpStrip(){}
"""


def texts(tr):
    return {}
