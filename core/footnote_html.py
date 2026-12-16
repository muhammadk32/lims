"""Sanitizer + detection helpers for rich-text report footnotes.

Footnote fields (default_remarks / methodology_note / interpretation_note)
are edited through a small formatting toolbar and stored as a limited HTML
subset. This module strips everything outside that subset before the value
is persisted, so report templates can render it with `|safe`-style filters
and the PDF builders can convert it to ReportLab mini-HTML.
"""
import re
from html import escape, unescape
from html.parser import HTMLParser

# Tags the toolbar (and reasonable paste content) may produce.
_ALLOWED_TAGS = {
    'b', 'strong', 'i', 'em', 'u', 'ins', 'strike', 's', 'del',
    'br', 'p', 'div', 'span', 'center',
    'ul', 'ol', 'li',
    'table', 'thead', 'tbody', 'tfoot', 'tr', 'td', 'th',
    'font', 'blockquote', 'pre',
    'h1', 'h2', 'h3', 'h4', 'h5', 'h6',
}
_SKIP_TAGS = {'script', 'style', 'head', 'title', 'iframe', 'object', 'embed'}
_VOID_TAGS = {'br'}
_ALIGN_VALUES = {'left', 'center', 'right', 'justify'}
_FONT_SIZE_RE = re.compile(r'^\d+(?:\.\d+)?(?:pt|px|em|%)?$', re.I)
_LEN_RE = re.compile(r'^\d+(?:\.\d+)?(?:px|%|em|rem)?$', re.I)
_HTML_TAG_RE = re.compile(r'<\s*/?\s*[a-zA-Z][^>]*>')


def contains_html(text):
    """True when the value looks like markup rather than plain text."""
    return bool(text) and bool(_HTML_TAG_RE.search(str(text)))


def _clean_attrs(tag, attrs):
    d = {k.lower(): (v or '') for k, v in attrs}
    out = []

    align = d.get('align', '').strip().lower()
    if align in _ALIGN_VALUES:
        out.append(f' align="{align}"')

    # Keep only whitelisted declarations from inline styles.
    decls = []
    for part in (d.get('style') or '').split(';'):
        if ':' not in part:
            continue
        k, v = (x.strip().lower() for x in part.split(':', 1))
        if k == 'text-align' and v in _ALIGN_VALUES:
            decls.append(f'text-align:{v}')
        elif k == 'font-size' and _FONT_SIZE_RE.match(v):
            decls.append(f'font-size:{v}')
        elif k == 'display' and v in ('flex', 'inline-flex', 'inline-block'):
            decls.append(f'display:{v}')
        elif k in ('gap', 'min-width', 'width', 'max-width', 'margin') \
                and _LEN_RE.match(v):
            decls.append(f'{k}:{v}')
        elif k == 'font-weight' and (
                v in ('normal', 'bold', 'bolder', 'lighter')
                or re.match(r'^[1-9]00$', v)):
            decls.append(f'font-weight:{v}')
    if decls:
        out.append(' style="' + ';'.join(decls) + '"')

    if tag == 'font':
        size = d.get('size', '').strip()
        if size in {'1', '2', '3', '4', '5', '6', '7'}:
            out.append(f' size="{size}"')

    if tag in ('td', 'th'):
        for a in ('colspan', 'rowspan'):
            v = d.get(a, '').strip()
            if v.isdigit() and 1 <= int(v) <= 20:
                out.append(f' {a}="{v}"')

    if tag == 'table' and d.get('class', '').strip() == 'rt-kv':
        out.append(' class="rt-kv"')

    return ''.join(out)


class _FootnoteSanitizer(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out = []
        self._skip = []

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if self._skip:
            if tag in _SKIP_TAGS:
                self._skip.append(tag)
            return
        if tag in _SKIP_TAGS:
            self._skip.append(tag)
            return
        if tag not in _ALLOWED_TAGS:
            return
        if tag in _VOID_TAGS:
            self.out.append('<br>')
            return
        self.out.append(f'<{tag}{_clean_attrs(tag, attrs)}>')

    def handle_startendtag(self, tag, attrs):
        tag = tag.lower()
        if self._skip or tag not in _ALLOWED_TAGS:
            return
        if tag in _VOID_TAGS:
            self.out.append('<br>')
            return
        self.out.append(f'<{tag}{_clean_attrs(tag, attrs)}>')
        if tag not in _VOID_TAGS:
            self.out.append(f'</{tag}>')

    def handle_endtag(self, tag):
        tag = tag.lower()
        if self._skip:
            if tag == self._skip[-1]:
                self._skip.pop()
            return
        if tag in _ALLOWED_TAGS and tag not in _VOID_TAGS:
            self.out.append(f'</{tag}>')

    def handle_data(self, data):
        if not self._skip:
            self.out.append(escape(data))


def sanitize_footnote_html(text):
    """Return `text` unchanged when it is plain text; otherwise return a
    sanitized HTML string containing only the allowed footnote subset."""
    if text is None:
        return ''
    s = str(text)
    if not s.strip():
        return ''
    if not contains_html(s):
        return s
    parser = _FootnoteSanitizer()
    try:
        parser.feed(s)
        parser.close()
    except Exception:
        return escape(s)
    return ''.join(parser.out).strip()


_TAG_STRIP_RE = re.compile(r'<[^>]+>')


def footnote_has_text(text):
    """True when the value contains real text — not just tags, <br>s,
    &nbsp; entities or whitespace (e.g. empty rich-text editor output)."""
    if text is None:
        return False
    s = _TAG_STRIP_RE.sub(' ', str(text))
    s = unescape(s).strip()
    if not s or s.lower() in ('none', 'null'):
        return False
    return True


def footnote_to_display_html(text):
    """HTML safe to drop into a contenteditable/report: sanitized markup,
    or escaped plain text with newlines converted to <br>."""
    s = str(text or '')
    if not s.strip():
        return ''
    if contains_html(s):
        return sanitize_footnote_html(s)
    # Normalize each line so wrapped/plain-text footnotes always start at
    # the left margin — no indent carried over from the editor.
    s = '\n'.join(line.strip() for line in s.splitlines())
    return escape(s.replace('\r\n', '\n').replace('\r', '\n')).replace('\n', '<br>')
