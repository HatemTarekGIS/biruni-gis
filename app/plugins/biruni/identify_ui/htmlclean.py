"""The answer of a map service, when it is HTML, made safe to show: only a short list of tags is kept and none of
their attributes except a link's address and the spans of a table cell. Scripts, styles, frames, forms, pictures and
every other thing that could load something or run something are dropped (pictures become their description). No
Qt here, so it can be tested alone."""
import html
import re
from html.parser import HTMLParser

MAX_IN = 400_000
KEEP = frozenset({"p", "br", "b", "strong", "i", "em", "u", "ul", "ol", "li", "table", "thead", "tbody", "tr", "td",
                  "th", "h1", "h2", "h3", "h4", "h5", "h6", "div", "span", "pre", "code", "hr", "a", "caption", "small"})
DROP_WITH_CONTENT = frozenset({"script", "style", "iframe", "object", "embed", "applet", "noscript", "template", "head",
                               "title", "svg", "math", "select", "textarea", "button", "form", "frameset"})
VOID = frozenset({"br", "hr"})
LOOKS_HTML = re.compile(r"</?(?:html|body|table|div|p|br|ul|ol|h[1-6]|span|a|b|i|tr|td)\b", re.IGNORECASE)
SAFE_HREF = re.compile(r"^(?:https?://|mailto:)[^\s\x00-\x1f]{1,2000}$", re.IGNORECASE)


def looks_like_html(text):
    return bool(text) and bool(LOOKS_HTML.search(text[:MAX_IN]))


class _Cleaner(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out = []
        self._skip = 0
        self._in_head = False
        self._open = []

    def handle_starttag(self, tag, attrs):
        if self._skip and self._in_head and (tag == "body" or tag in KEEP):
            self._skip = 0             # a <head> that was never closed ends where the page's text begins
        if self._skip:
            if tag in DROP_WITH_CONTENT:
                self._skip += 1
            return
        if tag in DROP_WITH_CONTENT:
            self._skip, self._in_head = 1, tag == "head"
            return
        a = dict(attrs)
        if tag == "img":
            alt = (a.get("alt") or a.get("title") or "").strip()
            if alt:
                self.out.append(html.escape(alt))
            return
        if tag not in KEEP:
            return
        extra = ""
        if tag == "a":
            href = (a.get("href") or "").strip()
            if SAFE_HREF.match(href):
                extra = f' href="{html.escape(href, quote=True)}"'
        elif tag in ("td", "th"):
            for name in ("colspan", "rowspan"):
                v = (a.get(name) or "").strip()
                if v.isdigit() and 0 < int(v) < 100:
                    extra += f' {name}="{int(v)}"'
        self.out.append(f"<{tag}{extra}>")
        if tag not in VOID:
            self._open.append(tag)

    def handle_startendtag(self, tag, attrs):
        if tag in DROP_WITH_CONTENT:       # <script/>, <svg/>: nothing inside, and no end tag will come
            return
        self.handle_starttag(tag, attrs)
        if tag not in VOID and tag in KEEP and not self._skip and self._open and self._open[-1] == tag:
            self._open.pop()
            self.out.append(f"</{tag}>")

    def handle_endtag(self, tag):
        if self._skip:
            if tag in DROP_WITH_CONTENT:
                self._skip -= 1
            return
        if tag in KEEP and tag not in VOID and tag in self._open:
            while self._open:
                top = self._open.pop()
                self.out.append(f"</{top}>")
                if top == tag:
                    break

    def handle_data(self, data):
        if not self._skip:
            self.out.append(html.escape(data))

    def close(self):
        super().close()
        while self._open:
            self.out.append(f"</{self._open.pop()}>")


def sanitize(text):
    """The safe form of an HTML answer, as HTML (a short list of tags, no scripts, no remote loads)."""
    raw = str(text or "")[:MAX_IN]
    parser = _Cleaner()
    try:
        parser.feed(raw)
        parser.close()
    except Exception:  # noqa: BLE001 - a page the parser cannot read is shown as plain text
        return "<pre>" + html.escape(raw) + "</pre>"
    return "".join(parser.out)


def plain_text(safe_html):
    """The words of a sanitized answer without tags."""
    return html.unescape(re.sub(r"<[^>]+>", " ", safe_html or "")).strip()
