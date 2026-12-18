"""Phone page module: the direction the camera pointed at when a photo was taken.

Seam only for now (package P0): the three functions below are called from the capture handler and from showDir, each
behind a typeof check, and do nothing. The heading package replaces them. Contract:
- hdgShow(h): the angle the on-screen arrow shows for the top-edge heading h; returns a number (h when unchanged).
- hdgShot(fallback): the heading to use for this shot (a number in degrees), or the fallback when there is no sample.
- hdgMeta(meta, file): adds `hd` to the photo's meta, and sets meta.compass to the better value; `file` is the camera's file.
"""

CSS = ""

HTML = ""

JS = r"""/* ---- camera direction (see page_heading.py) ---- */
function hdgShow(h){return h}
function hdgShot(fallback){return fallback}
function hdgMeta(meta,file){}
"""


def texts(tr):
    return {}
