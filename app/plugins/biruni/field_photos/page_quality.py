"""Phone page module: the picture-quality check right after the camera returns.

Seam only for now (package P0): the two functions below are called from the capture handler behind a typeof check and
do nothing. The quality package replaces them. Contract:
- pqGate(blob): awaited before the photo's meta is built. Returns null (no verdict), or an object {pq, hint, retake}:
  `pq` the record for meta.pq (or absent), `hint` a short text for the "kept" toast (or absent), `retake` true when the
  picture was thrown away on the surveyor's tap and the camera was started again with shotAgain(); the handler then
  stores nothing.
- pqAfter(it, pg, base): called once the item is stored with the same `pg`; `base` is the shot's pending object, the
  argument shotAgain(base) needs when the surveyor taps Retake after the item is stored.
"""

CSS = ""

HTML = ""

JS = r"""/* ---- picture quality (see page_quality.py) ---- */
async function pqGate(blob){return null}
function pqAfter(it,pg,base){}
"""


def texts(tr):
    return {}
