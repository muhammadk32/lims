"""Shared helpers for report-table rendering.

Sorting, range resolution, HTML sanitizing, color normalization, result
flagging, and qualitative-result detection — used by results_table and the
PCR/histopathology blocks.
"""
import re

from modules.tests.ranges import resolve_range_for_order as _rrfo_raw


def _sorted_children(item):
    """Sort an item's children by the panel's saved sort_order."""
    if not getattr(item, 'children', None):
        return []
    try:
        from modules.tests.models import PanelParameter
        links = (PanelParameter.query
                 .filter_by(panel_id=item.test_id)
                 .order_by(PanelParameter.sort_order.asc())
                 .all())
        order_map = {link.test_id: link.sort_order for link in links}
        return sorted(item.children, key=lambda c: order_map.get(c.test_id, 9999))
    except Exception:
        return item.children



def _rrfo(test, order, item=None):
    """Wrap resolve_range_for_order: strip all HTML, return plain text.

    Handles the common case where the stored range is a Word-paste blob:
    - Truncated HTML fragments like '<p class="MsoNormal" ...>Interprer'
    - Full HTML with prose + numbers
    - Clean text ranges like '10 - 140'

    Strategy:
      1. If raw is already a plain range, return it.
      2. If raw is HTML/prose garbage, try to extract 'num - num' pattern.
      3. If nothing usable found, return '-'.
    """
    try:
        raw = _rrfo_raw(test, order, item)
    except Exception:
        return '-'
    if not raw:
        return '-'
    import re as _r
    s = str(raw).strip()

    # Fast path: already a clean short range
    if len(s) <= 40 and not s.startswith('<') and _r.search(r'\d', s):
        s_clean = _r.sub(r'\s+', ' ', s).strip()
        return s_clean or '-'

    # Try to extract a numeric range from anywhere in the raw string first
    # (works even when HTML is truncated mid-tag)
    range_match = _r.search(r'\d+(?:\.\d+)?\s*[-–]\s*\d+(?:\.\d+)?', s)
    if range_match:
        return range_match.group(0).strip()

    # Fall back: strip HTML tags and inspect what's left
    stripped = _r.sub(r'<[^>]*>', '', s)
    stripped = _r.sub(r'<[^>]*$', '', stripped)
    stripped = stripped.replace('<', '').replace('>', '')
    stripped = _r.sub(r'\s+', ' ', stripped).strip()

    # If the stripped text contains prose markers or is truncated, it is junk
    junk_markers = (
        'Interprer', 'Interpretation', 'MsoNormal', 'font-',
        'color:', 'face=', 'style=',
    )
    if any(j.lower() in stripped.lower() for j in junk_markers):
        return '-'

    # Truncated HTML (started with <p but no </p>)
    if s.startswith('<') and '</' not in s:
        return '-'

    return stripped or '-'


def _sanitize_para(html):
    """Clean up HTML fragments that break reportlab's paragraph parser.

    - Removes <p> with only <br> inside
    - Strips trailing <br> before closing </p>
    - Collapses multiple consecutive <br> to one
    """
    if not html:
        return ''
    import re
    s = str(html)
    # empty <p>...</p> with only whitespace or brs
    s = re.sub(r'<p>\s*(?:<br\s*/?>\s*)*</p>', '', s, flags=re.I)
    # brs before </p>
    s = re.sub(r'(?:<br\s*/?>\s*)+</p>', '</p>', s, flags=re.I)
    # brs right after <p>
    s = re.sub(r'<p>\s*(?:<br\s*/?>\s*)+', '<p>', s, flags=re.I)
    # collapse runs
    s = re.sub(r'(?:<br\s*/?>\s*){3,}', '<br/>', s, flags=re.I)
    return s.strip()


_PDF_NAMED_COLORS = {
    'black': '#000000', 'white': '#ffffff', 'red': '#ff0000',
    'green': '#008000', 'blue': '#0000ff', 'gray': '#808080',
    'grey': '#808080', 'maroon': '#800000', 'navy': '#000080',
    'teal': '#008080', 'olive': '#808000', 'purple': '#800080',
    'orange': '#ffa500', 'yellow': '#ffff00', 'silver': '#c0c0c0',
}


def _norm_pdf_color(c):
    """Normalise a CSS color to #rrggbb for ReportLab <font color>."""
    c = (c or '').strip().strip('"\'')
    if not c:
        return None
    if c.lower().startswith('rgb'):
        nums = re.findall(r'[\d.]+', c)[:3]
        if len(nums) == 3:
            return '#%02x%02x%02x' % tuple(
                max(0, min(255, int(round(float(n))))) for n in nums)
        return None
    if re.fullmatch(r'#[0-9a-fA-F]{3}', c):
        return '#' + ''.join(ch * 2 for ch in c[1:])
    if re.fullmatch(r'#[0-9a-fA-F]{6}(?:[0-9a-fA-F]{2})?', c):
        return c[:7]
    return _PDF_NAMED_COLORS.get(c.lower())


def _flag_result(normal_range, result_value):
    """Return 'normal' | 'abnormal' | 'unknown'."""
    try:
        from modules.results.validators import check_result
        return check_result(normal_range, result_value)
    except Exception:
        return 'unknown'


_QUALITATIVE_TERMS = {
    'negative', 'positive', 'reactive', 'non reactive', 'nonreactive',
    'detected', 'not detected', 'borderline', 'equivocal',
    'indeterminate', 'invalid', 'weak positive', 'weak negative',
    'weakly positive', 'weakly negative', 'weakly reactive',
    'weakly non reactive', 'weakly nonreactive',
    'negative positive', 'positive negative',
}
_NON_TABULAR_FORMATS = {
    'pcr', 'pcr_quant', 'molecular', 'culture', 'culture_sensitivity',
    'histopath', 'histopathology', 'histo', 'microscopy',
}


def _qualitative_norm(value):
    return re.sub(
        r'\s+', ' ',
        re.sub(r'[^a-z0-9]+', ' ', str(value or '').lower())
    ).strip()


def _is_qualitative_value(value):
    norm = _qualitative_norm(value)
    if not norm:
        return False
    if norm in _QUALITATIVE_TERMS:
        return True
    parts = [p for p in re.split(r'[/,;|]+', str(value or '')) if p.strip()]
    return bool(parts) and all(
        _qualitative_norm(part) in _QUALITATIVE_TERMS for part in parts
    )


def _emptyish_report_value(value):
    if value is None:
        return True
    s = str(value).strip()
    if not s or s.lower() in {'-', '—', '–', '―', 'n/a', 'na', 'none'}:
        return True
    return _is_qualitative_value(s)


def _is_qualitative_panel(item, order):
    """True when every rendered child looks like a qualitative result."""
    panel_test = getattr(item, 'test', None)
    panel_fmt = (getattr(panel_test, 'result_format', '') or '').lower()
    if panel_fmt in _NON_TABULAR_FORMATS:
        return False

    rows = [c for c in _sorted_children(item) if getattr(c, 'test', None)]
    if not rows:
        return False

    for child in rows:
        test = child.test
        fmt = (getattr(test, 'result_format', '') or '').lower()
        if fmt in _NON_TABULAR_FORMATS:
            return False
        if fmt == 'qualitative' or _is_qualitative_value(
                getattr(child, 'result_value', None)):
            continue
        try:
            range_text = _rrfo(test, order, child)
        except Exception:
            range_text = '-'
        if (_emptyish_report_value(getattr(test, 'unit', None))
                and _emptyish_report_value(range_text)):
            continue
        return False
    return True


# ---------------------------------------------------------------------------
# Rich-text footnote conversion (toolbar HTML -> ReportLab paragraph blocks)
# ---------------------------------------------------------------------------

from html.parser import HTMLParser as _HTMLParser
from xml.sax.saxutils import escape as _xesc

_FN_HTML_TAG_RE = re.compile(r'<\s*/?\s*[a-zA-Z][^>]*>')
_FN_SKIP_TAGS = {'script', 'style', 'head', 'title'}
_FN_VOID_TAGS = {'br', 'hr', 'img', 'input', 'meta', 'link'}
_FN_INLINE = {
    'b': 'b', 'strong': 'b',
    'i': 'i', 'em': 'i',
    'u': 'u', 'ins': 'u',
    'strike': 'strike', 's': 'strike', 'del': 'strike',
}
_FN_FONT_SIZE = {'1': 8, '2': 8, '3': None, '4': 12, '5': 12, '6': 14, '7': 14}
_FN_ALIGN_RE = re.compile(r'text-align\s*:\s*(left|center|right|justify)', re.I)
_FN_FONTSIZE_RE = re.compile(r'font-size\s*:\s*(\d+(?:\.\d+)?)(pt|px|em|%)?', re.I)
_FN_BLOCK_TAGS = {
    'p', 'div', 'pre', 'blockquote', 'section', 'article', 'header', 'footer',
    'main', 'aside', 'figure', 'figcaption', 'center', 'dl', 'dt', 'dd',
    'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'hr', 'caption',
}
_FN_ROW_TAGS = {'thead', 'tbody', 'tfoot', 'tr', 'td', 'th', 'li'}


def _fn_align(attrs):
    a = (attrs.get('align') or '').strip().lower()
    if a in ('left', 'center', 'right', 'justify'):
        return a
    m = _FN_ALIGN_RE.search(attrs.get('style') or '')
    return m.group(1).lower() if m else None


def _fn_font_pt(attrs, tag):
    if tag == 'font':
        sz = (attrs.get('size') or '').strip()
        if sz in _FN_FONT_SIZE:
            return _FN_FONT_SIZE[sz]
    m = _FN_FONTSIZE_RE.search(attrs.get('style') or '')
    if not m:
        return None
    unit = (m.group(2) or 'pt').lower()
    if unit in ('em', '%'):
        return None
    val = float(m.group(1))
    return val * 0.75 if unit == 'px' else val


def _fn_wrap(seg, new, old):
    out = seg
    if new.get('size') and not old.get('size'):
        out = f'<font size="{new["size"]}">{out}</font>'
    for key, tag in (('b', 'b'), ('i', 'i'), ('u', 'u'), ('strike', 'strike')):
        if new.get(key) and not old.get(key):
            out = f'<{tag}>{out}</{tag}>'
    return out


class _FnDomParser(_HTMLParser):
    """Tiny DOM builder for the sanitized footnote HTML subset."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = []
        self._stack = [(None, self.root)]

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if tag in _FN_SKIP_TAGS:
            return
        node = {'tag': tag, 'attrs': dict(attrs), 'children': []}
        self._stack[-1][1].append(node)
        if tag not in _FN_VOID_TAGS:
            self._stack.append((tag, node['children']))

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag.lower() not in _FN_VOID_TAGS:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        tag = tag.lower()
        for i in range(len(self._stack) - 1, 0, -1):
            if self._stack[i][0] == tag:
                del self._stack[i:]
                return

    def handle_data(self, data):
        if data:
            self._stack[-1][1].append(data)


def _fn_txt(t):
    s = (_xesc(t).replace('\xa0', '&nbsp;')
         .replace('\u2003', '&nbsp;&nbsp;&nbsp;&nbsp;'))
    # Tabs and runs of spaces must survive as &nbsp; so aligned text
    # (e.g. "DEFICIENT:        <20") keeps its columns in the PDF.
    s = s.replace('\t', '&nbsp;' * 8)
    s = re.sub(r' {2,}', lambda m: '&nbsp;' * len(m.group(0)), s)
    return s.replace('\r\n', '\n').replace('\r', '\n').replace('\n', '<br/>')


def _fn_spacer_width(attrs):
    """px width of an empty inline-block spacer span, else None."""
    style = (attrs.get('style') or '').lower().replace(' ', '')
    if 'display:inline-block' not in style:
        return None
    m = re.search(r'width:(\d+(?:\.\d+)?)px', style)
    return float(m.group(1)) if m else None


def _fn_is_flex(attrs):
    return 'display:flex' in (attrs.get('style') or '').replace(' ', '').lower()


def rich_text_to_blocks(raw):
    """Convert footnote text (plain or sanitized HTML) to a list of
    (inline_html, alignment) blocks for ReportLab Paragraphs."""
    if raw is None:
        return []
    s = str(raw)
    if not s.strip():
        return []

    if not _FN_HTML_TAG_RE.search(s):
        txt = _fn_txt(s)
        return [(txt, 'left')] if txt.strip() else []

    parser = _FnDomParser()
    try:
        parser.feed(s)
        parser.close()
    except Exception:
        txt = _fn_txt(s)
        return [(txt, 'left')] if txt.strip() else []

    blocks = []

    class _St:
        __slots__ = ('blocks', 'cur')

        def __init__(self):
            self.blocks = []
            self.cur = []

        def flush(self, align='left'):
            h = ''.join(self.cur).strip()
            self.cur.clear()
            if h:
                self.blocks.append((h, align))

    def _rows(tbl):
        rows = []
        for sec in tbl['children']:
            if not isinstance(sec, dict):
                continue
            if sec['tag'] in ('thead', 'tbody', 'tfoot'):
                rows.extend(c for c in sec['children']
                            if isinstance(c, dict) and c['tag'] == 'tr')
            elif sec['tag'] == 'tr':
                rows.append(sec)
        return rows

    def _table(tbl, ctx, align, st):
        st.flush(align)
        tbl_align = _fn_align(tbl['attrs']) or align
        for tr in _rows(tbl):
            cells = []
            for cell in tr['children']:
                if not isinstance(cell, dict) or cell['tag'] not in ('td', 'th'):
                    continue
                cs = _St()
                walk(cell['children'], ctx, tbl_align, cs)
                cs.flush(tbl_align)
                cells.append('<br/>'.join(h for h, _a in cs.blocks))
            if not cells:
                continue
            row_html = (': '.join(cells) if len(cells) == 2
                        else ' | '.join(cells))
            tr_align = _fn_align(tr['attrs']) or tbl_align
            st.blocks.append((row_html, tr_align))

    def _flex_row(div, ctx, align, st):
        """div[style*='display:flex'] -> one block, cells joined like a row."""
        st.flush(align)
        cells = []
        for ch in div['children']:
            if isinstance(ch, str):
                if ch.strip():
                    cells.append(_fn_txt(ch))
                continue
            if not isinstance(ch, dict) or ch['tag'] in _FN_SKIP_TAGS:
                continue
            cs = _St()
            walk([ch], ctx, align, cs)
            cs.flush(align)
            cells.append('<br/>'.join(h for h, _a in cs.blocks))
        cells = [c for c in cells if c]
        if not cells:
            return
        first = cells[0].rstrip()
        first_text = re.sub(r'<[^>]+>', '', first).rstrip()
        if len(cells) == 2:
            row_html = first + (' ' if first_text.endswith((':', ';')) else ' : ') + cells[1]
        else:
            row_html = ' | '.join(cells)
        st.blocks.append((row_html, _fn_align(div['attrs']) or align))

    def walk(nodes, ctx, align, st):
        for n in nodes:
            if isinstance(n, str):
                st.cur.append(_fn_txt(n))
                continue
            tag = n['tag']
            attrs = n['attrs']
            if tag in _FN_SKIP_TAGS:
                continue
            if tag == 'br':
                st.cur.append('<br/>')
                continue
            if tag == 'hr':
                st.flush(align)
                continue
            if tag in ('ul', 'ol'):
                st.flush(align)
                idx = 0
                for li in n['children']:
                    if not isinstance(li, dict) or li['tag'] != 'li':
                        continue
                    idx += 1
                    st.cur.append(_xesc('• ' if tag == 'ul' else f'{idx}. '))
                    walk(li['children'], ctx, align, st)
                    st.flush(align)
                continue
            if tag == 'table':
                _table(n, ctx, align, st)
                continue
            if tag == 'div' and _fn_is_flex(attrs):
                _flex_row(n, ctx, align, st)
                continue
            if tag in _FN_BLOCK_TAGS:
                new_align = (_fn_align(attrs)
                             or ('center' if tag == 'center' else None)
                             or align)
                st.flush(align)
                walk(n['children'], ctx, new_align, st)
                st.flush(new_align)
                continue
            if tag in _FN_ROW_TAGS:
                # Stray row/cell/list-item outside its parent — render as a block.
                new_align = _fn_align(attrs) or align
                st.flush(align)
                if tag == 'li':
                    st.cur.append('• ')
                walk(n['children'], ctx, new_align, st)
                st.flush(new_align)
                continue
            if tag == 'span':
                w = _fn_spacer_width(attrs)
                if w and not n['children']:
                    st.cur.append('&nbsp;' * max(1, int(round(w / 3))))
                    continue
            # Inline formatting tags.
            newctx = dict(ctx)
            mapped = _FN_INLINE.get(tag)
            if mapped:
                newctx[mapped] = True
            elif tag in ('font', 'span'):
                pt = _fn_font_pt(attrs, tag)
                if pt:
                    newctx['size'] = pt
                fw = (attrs.get('style') or '').lower().replace(' ', '')
                if 'font-weight:bold' in fw or re.search(r'font-weight:[6-9]00', fw):
                    newctx['b'] = True
            else:
                walk(n['children'], ctx, align, st)  # unwrap unknown tags
                continue
            start = len(st.cur)
            walk(n['children'], newctx, align, st)
            seg = ''.join(st.cur[start:])
            del st.cur[start:]
            st.cur.append(_fn_wrap(seg, newctx, ctx))

    root = _St()
    walk(parser.root, {}, 'left', root)
    root.flush('left')
    return root.blocks


def footnote_blocks_for(test, remarks_label='Default Remarks',
                        remarks_attr='default_remarks'):
    """Ordered (Interpretation -> Methodology -> Remarks) labeled blocks.

    Returns list of (inline_html, align); sections separated by a blank block.
    """
    from core.footnote_html import footnote_has_text
    out = []
    for attr, label in (
            ('interpretation_note', 'Interpretation'),
            ('methodology_note', 'Methodology'),
            (remarks_attr, remarks_label)):
        raw = getattr(test, attr, None)
        if not footnote_has_text(raw):
            continue
        blocks = rich_text_to_blocks(raw)
        if not blocks:
            continue
        if out:
            out.append(('', 'left'))
        html, al = blocks[0]
        blocks[0] = (f'<b>{label}:</b><br/>' + html, al)
        out.extend(blocks)
    return out


_FN_ALIGN_MAP = {'left': 0, 'center': 1, 'right': 2, 'justify': 4}


def footnote_paragraphs(blocks, base_style):
    """blocks -> list of Paragraph flowables (full-width path)."""
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import Paragraph
    cache = {}
    paras = []
    for html, al in blocks:
        # Report footnotes always render left-aligned — pasted center/
        # right alignment would make wrapped lines shift inward.
        al = 'left'
        if al not in cache:
            cache[al] = ParagraphStyle(
                f'Fn{al.title()}', parent=base_style,
                alignment=_FN_ALIGN_MAP[al])
        paras.append(Paragraph(html or ' ', cache[al]))
    return paras


def footnote_cell_flowable(blocks, base_style, width):
    """blocks -> single flowable suitable for a table cell.

    Single left-aligned block -> Paragraph (legacy behaviour). Anything
    richer -> borderless single-column Table of Paragraphs so per-block
    alignment survives inside the cell.
    """
    from reportlab.platypus import Table, TableStyle
    paras = footnote_paragraphs(blocks, base_style)
    if not paras:
        return None
    if len(paras) == 1 and blocks[0][1] in (None, 'left'):
        return paras[0]
    inner = Table([[p] for p in paras], colWidths=[width])
    inner.setStyle(TableStyle([
        ('LEFTPADDING', (0, 0), (-1, -1), 0),
        ('RIGHTPADDING', (0, 0), (-1, -1), 0),
        ('TOPPADDING', (0, 0), (-1, -1), 0),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 0),
    ]))
    return inner
