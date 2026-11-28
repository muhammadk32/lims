"""Results table — grouped by panel, with abnormal highlighting."""
import re
from reportlab.lib import colors
from modules.tests.ranges import (
    resolve_range_for_order as _rrfo_raw,
    critical_for_order as _cfo,
    evaluate_for_order as _efo,
    pick_range_for_patient as _prfp,
)
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, Table, TableStyle, HRFlowable, Spacer, PageBreak

from .branding import _get_lab, _hex
from .culture_table import _culture_block as _culture_flowables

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



def _rrfo(test, order):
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
        raw = _rrfo_raw(test, order)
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


def _pcr_clean_html(html):
    """Convert TinyMCE-style HTML into ReportLab Paragraph-safe markup.

    Keeps bold/italic/underline/strike, font colors and sizes, headings,
    bulleted lists and simple tables so PCR text sections stay formatted
    in the PDF instead of collapsing to flat text.
    """
    if not html:
        return ''
    h = str(html)

    # Headings -> bold + larger font
    def _head(m):
        size = {1: 14, 2: 13, 3: 12}.get(len(m.group(1)), 11)
        return f'<br/><b><font size="{size}">{m.group(2)}</font></b><br/>'
    h = re.sub(r'<h([1-6])[^>]*>(.*?)</h\1>', _head, h, flags=re.I | re.S)

    # Lists -> bullet lines
    h = re.sub(r'<li[^>]*>', '\u2022 ', h, flags=re.I)
    h = re.sub(r'</li\s*>', '<br/>', h, flags=re.I)
    h = re.sub(r'</?(?:ul|ol)[^>]*>', '<br/>', h, flags=re.I)

    # Tables -> 'cell | cell' rows
    h = re.sub(r'</t[dh]\s*>', ' | ', h, flags=re.I)
    h = re.sub(r'</tr\s*>', '<br/>', h, flags=re.I)
    h = re.sub(r'</?(?:table|thead|tbody|tfoot|tr|td|th|caption|colgroup|col)[^>]*>', '', h, flags=re.I)

    # <span style="..."> -> ReportLab inline tags
    def _span(m):
        style = (m.group(1) or '').lower()
        inner = m.group(2)
        opens, closes = [], []
        cm = re.search(r'color\s*:\s*([^;]+)', style)
        if cm:
            col = _norm_pdf_color(cm.group(1))
            if col:
                opens.append(f'<font color="{col}">')
                closes.insert(0, '</font>')
        fs = re.search(r'font-size\s*:\s*([\d.]+)\s*(px|pt|em|rem)?', style)
        if fs:
            unit = fs.group(2) or 'px'
            pt = float(fs.group(1))
            if unit in ('em', 'rem'):
                pt *= 10
            elif unit == 'px':
                pt *= 0.75
            if 6 <= pt <= 24:
                opens.append(f'<font size="{pt:.0f}">')
                closes.insert(0, '</font>')
        fw = re.search(r'font-weight\s*:\s*([\w]+)', style)
        if fw and (fw.group(1) in ('bold', 'bolder')
                   or (fw.group(1).isdigit() and int(fw.group(1)) >= 600)):
            opens.append('<b>')
            closes.insert(0, '</b>')
        fi = re.search(r'font-style\s*:\s*([\w]+)', style)
        if fi and fi.group(1) in ('italic', 'oblique'):
            opens.append('<i>')
            closes.insert(0, '</i>')
        td = re.search(r'text-decoration\s*:\s*([^;]+)', style)
        if td:
            dec = td.group(1)
            if 'underline' in dec:
                opens.append('<u>')
                closes.insert(0, '</u>')
            if 'line-through' in dec:
                opens.append('<strike>')
                closes.insert(0, '</strike>')
        if not opens:
            return inner
        return ''.join(opens) + inner + ''.join(closes)

    h = re.sub(r'<span[^>]*style\s*=\s*["\']([^"\']*)["\'][^>]*>(.*?)</span>',
               _span, h, flags=re.I | re.S)
    h = re.sub(r'<span[^>]*>(.*?)</span>', r'\1', h, flags=re.I | re.S)

    # Semantic tags -> ReportLab tags
    h = re.sub(r'<strong[^>]*>', '<b>', h, flags=re.I)
    h = re.sub(r'</strong\s*>', '</b>', h, flags=re.I)
    h = re.sub(r'<em[^>]*>', '<i>', h, flags=re.I)
    h = re.sub(r'</em\s*>', '</i>', h, flags=re.I)

    # Paragraphs / divs / breaks
    h = re.sub(r'<br\s*/?>', '<br/>', h, flags=re.I)
    h = re.sub(r'</(?:p|div)\s*>', '<br/><br/>', h, flags=re.I)
    h = re.sub(r'<(?:p|div)[^>]*>', '', h, flags=re.I)

    # ReportLab only knows a few font faces — drop face attributes
    h = re.sub(r'\s*face\s*=\s*"[^"]*"', '', h, flags=re.I)
    # Strip remaining unsupported tags, keep inner text
    h = re.sub(r'<(?!/?(?:b|i|u|strike|super|sub|br|font)\b)[^>]+>', '', h, flags=re.I)

    h = re.sub(r'&nbsp;', ' ', h)
    h = re.sub(r'&ndash;', '\u2013', h)
    h = re.sub(r'&mdash;', '\u2014', h)
    h = re.sub(r'&amp;', '&', h)
    h = re.sub(r'[ \t]+', ' ', h)
    h = re.sub(r'(\s*<br/>\s*){3,}', '<br/><br/>', h)
    h = re.sub(r'&(?!(amp|lt|gt|quot|apos|#\d+|#x[0-9a-fA-F]+)\b)', '&amp;', h)
    return h.strip()


# ============================================================
# PCR rich-text -> ReportLab flowables
# Splits TinyMCE HTML into block-level chunks so per-paragraph
# alignment, indentation, spacing, line-height and tables survive.
# ============================================================
from html.parser import HTMLParser
from html import escape as _html_escape


class _PcrBlockParser(HTMLParser):
    """Walk TinyMCE HTML and emit block-level chunks."""

    SKIP = {'ul', 'ol', 'dl', 'dt', 'dd', 'thead', 'tbody', 'tfoot',
            'caption', 'colgroup', 'col', 'script', 'style'}
    TEXT_BLOCKS = {'p', 'div', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6',
                   'li', 'blockquote', 'pre', 'section', 'article',
                   'header', 'footer', 'address', 'figure', 'figcaption'}
    TABLE_TAGS = {'table', 'tr', 'td', 'th'}

    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.blocks = []
        self._mode = 'flow'          # 'flow' | 'table'
        self._table = None
        self._row = None
        self._cell = None            # {'tag':..., 'parts':[...]}
        self._btag = None
        self._battrs = None
        self._parts = []

    # ---------- internals ----------
    def _emit_block(self):
        if self._btag is not None:
            self.blocks.append({
                'kind': 'block', 'tag': self._btag,
                'attrs': self._battrs or {},
                'html': ''.join(self._parts),
            })
        self._btag = None
        self._battrs = None
        self._parts = []

    def _start_block(self, tag, attrs):
        if self._mode != 'flow':
            return
        self._emit_block()
        self._btag = tag
        self._battrs = dict(attrs)
        self._parts = []

    def _append(self, s):
        if self._mode == 'table':
            if self._cell is not None:
                self._cell['parts'].append(s)
        elif self._btag is not None:
            self._parts.append(s)
        else:
            self._btag, self._battrs, self._parts = 'p', {}, [s]

    def _append_data(self, s, escape=True):
        if escape:
            s = _html_escape(s, quote=False)
        if self._mode == 'table':
            if self._cell is not None:
                self._cell['parts'].append(s)
        elif self._btag is not None:
            self._parts.append(s)
        else:
            self._btag, self._battrs, self._parts = 'p', {}, [s]

    # ---------- parser callbacks ----------
    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if tag in self.SKIP:
            return
        if self._mode == 'table':
            if tag == 'tr':
                self._row = []
            elif tag in ('td', 'th'):
                self._cell = {'tag': tag, 'parts': []}
            elif self._cell is not None:
                raw = self.get_starttag_text()
                if raw:
                    self._cell['parts'].append(raw)
            return
        if tag == 'table':
            self._emit_block()
            self._mode = 'table'
            self._table = {'rows': []}
            self._row = None
            self._cell = None
            return
        if tag == 'hr':
            self._emit_block()
            self.blocks.append({'kind': 'hr'})
            return
        if tag == 'br':
            self._append('<br/>')
            return
        if tag in self.TEXT_BLOCKS:
            self._start_block(tag, attrs)
            return
        raw = self.get_starttag_text()
        if raw:
            self._append(raw)

    def handle_startendtag(self, tag, attrs):
        tag = tag.lower()
        if tag in ('br', 'hr'):
            self.handle_starttag(tag, attrs)
        # other self-closing tags are ignored (img etc. can't render)

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag in self.SKIP:
            return
        if self._mode == 'table':
            if tag in ('td', 'th') and self._cell is not None:
                self._cell['html'] = ''.join(self._cell['parts'])
                if self._row is not None:
                    self._row.append(self._cell)
                self._cell = None
            elif tag == 'tr' and self._row is not None:
                if self._table is not None:
                    self._table['rows'].append(self._row)
                self._row = None
            elif tag == 'table':
                if self._cell is not None and self._row is not None:
                    self._cell['html'] = ''.join(self._cell['parts'])
                    self._row.append(self._cell)
                    self._cell = None
                if self._row is not None and self._table is not None:
                    self._table['rows'].append(self._row)
                    self._row = None
                self.blocks.append({'kind': 'table', 'table': self._table})
                self._mode = 'flow'
                self._table = None
            return
        if tag in self.TEXT_BLOCKS:
            if self._btag == tag:
                self._emit_block()
            return
        if tag in ('br', 'hr') or tag in self.TABLE_TAGS:
            return
        self._append('</%s>' % tag)

    def handle_data(self, data):
        self._append_data(data, escape=True)

    def handle_entityref(self, name):
        self._append_data('&%s;' % name, escape=False)

    def handle_charref(self, name):
        self._append_data('&#%s;' % name, escape=False)

    def close(self):
        super().close()
        if self._mode == 'table':
            if self._cell is not None and self._row is not None:
                self._cell['html'] = ''.join(self._cell['parts'])
                self._row.append(self._cell)
                self._cell = None
            if self._row is not None and self._table is not None:
                self._table['rows'].append(self._row)
                self._row = None
            if self._table is not None:
                self.blocks.append({'kind': 'table', 'table': self._table})
            self._mode = 'flow'
            self._table = None
        self._emit_block()


def _pcr_parse(html):
    p = _PcrBlockParser()
    try:
        p.feed(html or '')
        p.close()
    except Exception:
        return []
    return p.blocks


def _pcr_px(style, *names):
    """Extract first matching px value from a style string -> points."""
    for n in names:
        m = re.search(n + r'\s*:\s*(-?[\d.]+)\s*px', style, re.I)
        if m:
            return float(m.group(1)) * 0.75
    return None


def _pcr_block_style(base, tag, attrs, idx):
    """Clone base ParagraphStyle with block-level formatting from attrs."""
    a = attrs or {}
    style = a.get('style') or ''
    kw = {}

    m = re.search(r'text-align\s*:\s*(left|right|center|justify)', style, re.I)
    if m:
        kw['alignment'] = {'left': 0, 'center': 1, 'right': 2, 'justify': 4}[
            m.group(1).lower()]

    left = _pcr_px(style, 'padding-left', 'margin-left')
    if left:
        kw['leftIndent'] = left
    before = _pcr_px(style, 'margin-top')
    after = _pcr_px(style, 'margin-bottom')
    if before is not None:
        kw['spaceBefore'] = max(0.0, before)
    if after is not None:
        kw['spaceAfter'] = max(0.0, after)

    lh = re.search(r'line-height\s*:\s*([\d.]+)', style, re.I)
    if lh:
        try:
            kw['leading'] = float(lh.group(1)) * getattr(base, 'fontSize', 9)
        except Exception:
            pass

    if tag in ('h1', 'h2', 'h3', 'h4', 'h5', 'h6'):
        kw['fontName'] = 'Helvetica-Bold'
        kw['fontSize'] = getattr(base, 'fontSize', 9) * {
            'h1': 1.35, 'h2': 1.22, 'h3': 1.12,
            'h4': 1.05, 'h5': 1.0, 'h6': 1.0}[tag]
    if tag == 'pre':
        kw['fontName'] = 'Courier'
    if tag == 'blockquote':
        kw['leftIndent'] = kw.get('leftIndent', 0) + 8

    if not kw:
        return base
    return ParagraphStyle('PcrBlk%d' % idx, parent=base, **kw)


def _pcr_table_flowable(tbl, base_style):
    """Build a ReportLab Table from parsed HTML table rows/cells."""
    rows = (tbl or {}).get('rows') or []
    grid = []
    for row in rows:
        r = []
        for cell in row:
            txt = _pcr_clean_html(cell.get('html', '')).strip()
            r.append((cell.get('tag') == 'th', txt))
        if r:
            grid.append(r)
    if not grid:
        return None

    ncols = max(len(r) for r in grid)
    cell_bold = ParagraphStyle('PcrCellB', parent=base_style,
                               fontName='Helvetica-Bold')
    data = []
    header_cmds = []
    for ri, r in enumerate(grid):
        cells = r + [(False, '')] * (ncols - len(r))
        data.append([
            Paragraph(txt if txt else ' ', cell_bold if hdr else base_style)
            for hdr, txt in cells
        ])
        for ci, (hdr, _t) in enumerate(cells):
            if hdr:
                header_cmds.append(('BACKGROUND', (ci, ri), (ci, ri),
                                    colors.HexColor('#dee2e6')))

    width = 170 * mm
    t = Table(data, colWidths=[width / ncols] * ncols, repeatRows=1)
    t.setStyle(TableStyle([
        ('LINEBELOW', (0, 0), (-1, -1), 0.4, colors.HexColor('#dee2e6')),
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('TOPPADDING', (0, 0), (-1, -1), 2),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 2),
        ('LEFTPADDING', (0, 0), (-1, -1), 3),
        ('RIGHTPADDING', (0, 0), (-1, -1), 3),
    ] + header_cmds))
    return t


def _pcr_flowables(html, base_style):
    """Convert PCR section HTML into ReportLab flowables preserving
    block-level formatting (alignment, indent, spacing, line-height,
    headings, lists, tables, rules)."""
    out = []
    blocks = _pcr_parse(html)
    if not blocks:
        cleaned = _pcr_clean_html(html)
        if cleaned:
            out.append(Paragraph(cleaned, base_style))
        return out
    for i, b in enumerate(blocks):
        kind = b.get('kind')
        if kind == 'hr':
            out.append(HRFlowable(width='100%', thickness=0.6,
                                  color=colors.HexColor('#adb5bd'),
                                  spaceBefore=2 * mm, spaceAfter=2 * mm))
        elif kind == 'table':
            t = _pcr_table_flowable(b.get('table'), base_style)
            if t is not None:
                out.append(t)
        elif kind == 'block':
            inner = _pcr_clean_html(b.get('html', '')).strip()
            if not inner:
                continue
            if b.get('tag') == 'pre':
                inner = re.sub(r'\n', '<br/>', inner)
            prefix = '\u2022  ' if b.get('tag') == 'li' else ''
            st = _pcr_block_style(base_style, b.get('tag'),
                                  b.get('attrs'), i)
            out.append(Paragraph(prefix + inner, st))
    return out


def _flag_result(normal_range, result_value):
    """Return 'normal' | 'abnormal' | 'unknown'."""
    try:
        from modules.results.validators import check_result
        return check_result(normal_range, result_value)
    except Exception:
        return 'unknown'


def _collect_histopath(bucket, item, order, width=None):
    """Render a histopathology / cytology narrative block into bucket."""
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER
    from reportlab.platypus import Paragraph, Table, TableStyle, Spacer
    from ._shared_style import resolve_section_titles

    styles = getSampleStyleSheet()
    from modules.results.models import Result
    r = Result.query.filter_by(order_item_id=item.id).first()
    if r is None:
        return

    content_fields = [
        getattr(r, 'biopsy_no', None),
        getattr(r, 'clinical_history_html', None),
        getattr(r, 'histopath_specimen_html', None),
        getattr(r, 'gross_html', None),
        getattr(r, 'microscopic_html', None),
        getattr(r, 'immuno_stains_html', None),
        getattr(r, 'final_diagnosis_html', None),
        getattr(r, 'comments_html', None),
        getattr(r, 'notes', None),
    ]
    if not any(content_fields):
        return

    title_style = ParagraphStyle('HpTitle', parent=styles['Normal'],
                                 fontSize=13, fontName='Helvetica-Bold',
                                 textColor=colors.black, alignment=TA_CENTER)
    spec_style = ParagraphStyle('HpSpec', parent=styles['Normal'],
                                fontSize=11, fontName='Helvetica-Bold',
                                textColor=colors.black)
    lbl_style = ParagraphStyle('HpLbl', parent=styles['Normal'],
                               fontSize=10, fontName='Helvetica-Bold',
                               textColor=colors.black)
    body_style = ParagraphStyle('HpBody', parent=styles['Normal'],
                                fontSize=11, leading=15)

    def _clean(html):
        if not html:
            return ''
        import re as _re
        h = str(html).replace('\r\n', '<br/>').replace('\n', '<br/>')
        # ReportLab only knows: Helvetica, Times-Roman, Courier, and Bold/Italic variants
        allowed = {
            'helvetica': 'Helvetica',
            'arial': 'Helvetica',
            'segoe ui': 'Helvetica',
            'times': 'Times-Roman',
            'times new roman': 'Times-Roman',
            'times-roman': 'Times-Roman',
            'courier': 'Courier',
            'courier new': 'Courier',
        }
        def _fix_font(m):
            face = (m.group(1) or '').strip().lower()
            mapped = allowed.get(face, 'Helvetica')
            return 'face="%s"' % mapped
        h = _re.sub(r'face="([^"]*)"', _fix_font, h, flags=_re.I)
        # Strip any <font ...> tags ReportLab still can't render
        h = _re.sub(r'</?font[^>]*>', '', h, flags=_re.I)
        return h

    bucket.append(Spacer(1, 1 * mm))

    _W = width if width else (170 * mm)

    def _fmt_dt(dt):
        from .base import _fmt_dt_pretty
        return _fmt_dt_pretty(dt) or '-'

    _titles = resolve_section_titles(item.test, default_label='')
    _title_txt = '<br/>'.join(_titles)
    _hdr_style = ParagraphStyle('HpHdr', parent=styles['Normal'],
                                fontSize=12, fontName='Helvetica-Bold',
                                textColor=colors.black, alignment=1)
    from .base import _reporting_dt as _rdt
    _dt_para = Paragraph(
        f'<b>Collection Date:</b> {_fmt_dt(getattr(order, "created_at", None))}<br/>'
        f'<b>Reporting Date:</b> {_fmt_dt(_rdt(order, [item]))}',
        ParagraphStyle('HpDt', parent=styles['Normal'], alignment=2,
                       fontSize=7, leading=9))
    from ._shared_style import centered_title_col_widths as _ctw
    _hdr_tbl = Table(
        [['', Paragraph(_title_txt, _hdr_style) if _titles else '', _dt_para]],
        colWidths=_ctw(_title_txt, _W))
    _hdr_tbl.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('LINEBELOW', (0, 0), (-1, -1), 0.6, colors.HexColor('#adb5bd')),
        ('LEFTPADDING', (0, 0), (-1, -1), 0),
        ('RIGHTPADDING', (0, 0), (-1, -1), 0),
        ('TOPPADDING', (0, 0), (-1, -1), 1),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 3),
    ]))
    bucket.append(_hdr_tbl)
    bucket.append(Spacer(1, 1 * mm))

    _name_tbl = Table([[Paragraph(item.test.name, spec_style)]], colWidths=[_W])
    _name_tbl.setStyle(TableStyle([
        ('LEFTPADDING', (0, 0), (-1, -1), 0),
        ('RIGHTPADDING', (0, 0), (-1, -1), 0),
        ('TOPPADDING', (0, 0), (-1, -1), 2),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 2),
        ('ROUNDEDCORNERS', [6, 6, 6, 6]),
    ]))
    bucket.append(_name_tbl)
    bucket.append(Spacer(1, 2 * mm))

    # Each finding field gets its own full-width rounded box, styled like the
    # Routine Microbiology report rows (bold label left, value right).
    def _field_box(label, html, highlight=False):
        if highlight:
            border_color = colors.HexColor('#bfdbfe')
            bg_color = colors.HexColor('#eff6ff')
        else:
            border_color = colors.HexColor('#adb5bd')
            bg_color = colors.white
        bt = Table(
            [[Paragraph(label.upper() + ':', lbl_style),
              Paragraph(_clean(html) if html else '', body_style)]],
            colWidths=[_W * 40 / 170, _W * 130 / 170])
        bt.setStyle(TableStyle([
            ('VALIGN', (0, 0), (-1, -1), 'TOP'),
            ('LEFTPADDING', (0, 0), (0, -1), 8),
            ('LEFTPADDING', (1, 0), (1, -1), 6),
            ('RIGHTPADDING', (0, 0), (-1, -1), 8),
            ('TOPPADDING', (0, 0), (-1, -1), 4),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
            ('BOX', (0, 0), (-1, -1), 0.5, border_color),
            ('ROUNDEDCORNERS', [3, 3, 3, 3]),
            ('BACKGROUND', (0, 0), (0, -1), colors.HexColor('#f8f9fa')),
            ('BACKGROUND', (1, 0), (1, -1), bg_color),
        ]))
        return bt

    _fields = [
        ('Biopsy/Cytology No', getattr(r, 'biopsy_no', None), False),
        ('Clinical History / Pre Op Dx', getattr(r, 'clinical_history_html', None), False),
        ('Specimen', getattr(r, 'histopath_specimen_html', None), False),
        ('Gross', getattr(r, 'gross_html', None), False),
        ('Microscopic Examination', getattr(r, 'microscopic_html', None), False),
        ('Immuno-Stains', getattr(r, 'immuno_stains_html', None), False),
        ('Final Diagnosis / Opinion', getattr(r, 'final_diagnosis_html', None), True),
        ('Comments', getattr(r, 'comments_html', None), False),
        ('Notes', getattr(r, 'notes', None), False),
    ]
    for _lbl_txt, _val, _hl in _fields:
        if _val:
            bucket.append(_field_box(_lbl_txt, _val, highlight=_hl))
            bucket.append(Spacer(1, 1.2 * mm))

    bucket.append(Spacer(1, 2 * mm))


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
            range_text = _rrfo(test, order)
        except Exception:
            range_text = '-'
        if (_emptyish_report_value(getattr(test, 'unit', None))
                and _emptyish_report_value(range_text)):
            continue
        return False
    return True


def _results_table(order, previous_map=None, date_labels=None, items_override=None, content_width=None):
    """Results table with panel grouping + previous results columns.

    previous_map: {test_name_lower: [(date, value), ...]}
    date_labels:  [datetime, datetime]  -- for column headers
    Returns (Table, notes_flowables, abnormal_count, critical_count).
    """
    previous_map = previous_map or {}
    date_labels = date_labels or []
    n_prev = len(date_labels)

    # PCR full-page takeover: single PCR item
    if items_override and len(items_override) == 1:
        _only = items_override[0]
        _fmt = (_only.test.result_format or '').lower()
        if _fmt in ('pcr', 'molecular', 'pcr_quant'):
            return _pcr_section(_only, order, content_width)

    lab = _get_lab()
    primary = _hex(lab['primary_color'])

    styles = getSampleStyleSheet()
    header_style = ParagraphStyle(
        'Hdr', parent=styles['Normal'], fontSize=9.5,
        textColor=colors.white, fontName='Helvetica-Bold',
    )
    cell_style = ParagraphStyle('Cell', parent=styles['Normal'], fontSize=9.5)
    cell_bold = ParagraphStyle(
        'CellBold', parent=styles['Normal'], fontSize=9.5, fontName='Helvetica-Bold',
    )
    cell_prev = ParagraphStyle(
        'CellPrev', parent=styles['Normal'], fontSize=9.5, alignment=1,
        textColor=colors.HexColor('#6c757d'),
    )
    cell_ctr = ParagraphStyle(
        'CellCtr', parent=styles['Normal'], fontSize=9.5, alignment=1,
    )
    cell_ctr_bold = ParagraphStyle(
        'CellCtrB', parent=styles['Normal'], fontSize=9.5,
        alignment=1, fontName='Helvetica-Bold',
    )

    def _range_cell(range_text, result_value=None):
        return Paragraph(_sanitize_para(range_text or '-') or '-', cell_ctr)

    def _result_cell(result_value, result_notes=None):
        from xml.sax.saxutils import escape as _esc
        txt = _esc(str(result_value).strip()) if result_value else '-'
        notes = str(result_notes).strip() if result_notes else ''
        if notes:
            txt += '<br/><font size="8" color="#6c757d"><i>%s</i></font>' % _esc(notes)
        return Paragraph(txt, cell_ctr_bold)

    def _remarks_row(text, ncols):
        from xml.sax.saxutils import escape as _esc
        return [Paragraph('<b>Remarks:</b> ' + _esc(str(text).strip()),
                          panel_sub_style)] + \
               [Paragraph('', cell_style)] * (ncols - 1)

    panel_header_style = ParagraphStyle(
        'PanelHdr', parent=styles['Normal'], fontSize=10,
        fontName='Helvetica-Bold', textColor=colors.HexColor('#1e40af'),
    )
    notes_style = ParagraphStyle(
        'RangeNotes', parent=styles['Normal'], fontSize=8.5,
        textColor=colors.HexColor('#495057'), leftIndent=10, spaceBefore=2,
    )
    panel_sub_style = ParagraphStyle(
        'PanelSub', parent=styles['Normal'], fontSize=9.5,
        textColor=colors.HexColor('#212529'), leftIndent=10,
    )
    section_header_style = ParagraphStyle(
        'SectionHdr', parent=styles['Normal'], fontSize=11,
        fontName='Helvetica-Bold', textColor=colors.black,
    )
    col_header_style = ParagraphStyle(
        'ColHdr', parent=styles['Normal'], fontSize=9.5,
        fontName='Helvetica-Bold', textColor=colors.black, alignment=1,
    )
    col_header_style_left = ParagraphStyle(
        'ColHdrL', parent=styles['Normal'], fontSize=9.5,
        fontName='Helvetica-Bold', textColor=colors.black, alignment=0,
    )
    dept_head_style = ParagraphStyle(
        'DeptHead', parent=styles['Normal'], fontSize=12,
        fontName='Helvetica-Bold', textColor=colors.black, alignment=1,
    )

    # Header row (used only if no categories exist)
    def fmt_date(d):
        from .base import _fmt_dt as _tz_fmt
        try:
            return _tz_fmt(d, '%d-%b-%y')
        except Exception:
            return '-'

    def _res_colhdr(date_str):
        # Two-line header: RESULT on top, date underneath in smaller type.
        return f'RESULT<br/><font size="7">{date_str}</font>'

    _cur_date_lbl = fmt_date(order.created_at) if order.created_at else '-'


    header_cells = [
        Paragraph('Test', header_style),
        Paragraph(fmt_date(order.created_at) if order.created_at else 'Result', header_style),
        Paragraph('Unit', header_style),
        Paragraph('Normal Range', header_style),
    ]
    for d in date_labels:
        header_cells.append(Paragraph(fmt_date(d), header_style))

    _last_test_id = None
    _sep_rows = []
    data = []
    _data_rep = []  # parallel to data: 1 = row belongs to a block WITH a REPEAT column
    notes_flowables = []
    notes_row_indices = []
    abnormal_rows = []
    critical_rows = []
    row_idx = 0
    _qual_rows = set()
    _qual_span_rows = set()
    _panel_rows = set()
    _banner_rows = set()
    _item_dates_rows = set()

    def prev_values_for(name, count=None):
        priors = previous_map.get((name or '').lower(), [])
        n = n_prev if count is None else count
        out = []
        for i in range(n):
            if i < len(priors):
                out.append(priors[i][1])
            else:
                out.append(None)
        return out

    def _prev_info_for(it):
        """(n_cols, [date_per_col]) for THIS item only.

        A historical RESULT column is only rendered when at least one
        parameter row in this panel/test actually has a prior result —
        panels with no history show just the current RESULT column.
        """
        if getattr(it, 'has_children', False):
            names = [c.test.name for c in _sorted_children(it)
                     if getattr(c, 'test', None)]
        else:
            names = [it.test.name if getattr(it, 'test', None) else '']
        n = 0
        dates = []
        for nm in names:
            priors = previous_map.get((nm or '').lower(), [])
            for i, (d, _v) in enumerate(priors[:n_prev]):
                if i + 1 > n:
                    n = i + 1
                while len(dates) <= i:
                    dates.append(None)
                if dates[i] is None:
                    dates[i] = d
        return n, dates[:n]

    def _collect_note(bucket, test, order_):
        # The normal range is already shown in the REFERENCE RANGE column —
        # do not repeat it as a note below the table.
        return

    def _collect_culture(bucket, item, order_):
        fmt = (item.test.result_format or '').lower()
        if fmt not in ('culture', 'culture_sensitivity'):
            return
        from modules.results.models import Result
        from core.models import CultureAntibiotic
        r = Result.query.filter_by(order_item_id=item.id).first()
        ab_rows = CultureAntibiotic.query.filter_by(order_item_id=item.id).all()

        # If antibiotic rows exist but Result parent is missing, render a synthetic Result
        # object so the culture table can still build (organism/specimen will be blank).
        if not r and ab_rows:
            class _SynthResult:
                # All culture fields the PDF block may reference
                culture_specimen = None
                culture_organism = None
                culture_direct_text = None
                culture_direct_note = None
                culture_zn_text = None
                culture_zn_note = None
                culture_gram_text = None
                culture_gram_note = None
                culture_comments_dd = None
                culture_comments_txt = None
                culture_bacteria_ids = None
                culture_no_sensitive = None
                culture_no_growth = None
                culture_mixed_growth = None
                culture_colony_count = None
                culture_incubation = None
                culture_notes = None
                entered_at = None
                result_value = None
                def __getattr__(self, name):
                    # Any other unknown attribute -> None instead of crashing
                    return None
            r = _SynthResult()

        if not r:
            # No result and no antibiotics — show the pending block.
            from reportlab.platypus import Paragraph, Spacer, Table, TableStyle
            from reportlab.lib import colors
            from reportlab.lib.units import mm
            st = getSampleStyleSheet()
            hdr = ParagraphStyle('CultHdr', parent=st['Normal'],
                                 fontSize=11, fontName='Helvetica-Bold',
                                 textColor=colors.white)
            pending = ParagraphStyle('CultP', parent=st['Normal'], fontSize=10)
            _pw = content_width if content_width else (170 * mm)
            tbl = Table(
                [[Paragraph('CULTURE & SENSITIVITY', hdr)],
                 [Paragraph(f'<b>{item.test.name}</b> — results pending.', pending)]],
                colWidths=[_pw]
            )
            tbl.setStyle(TableStyle([
                ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#1e40af')),
                ('BACKGROUND', (0, 1), (-1, 1), colors.white),
                ('BOX', (0, 0), (-1, -1), 0.5, colors.HexColor('#adb5bd')),
                ('GRID', (0, 0), (-1, -1), 0.4, colors.HexColor('#cccccc')),
                ('LEFTPADDING', (0, 0), (-1, -1), 6),
                ('RIGHTPADDING', (0, 0), (-1, -1), 6),
                ('TOPPADDING', (0, 0), (-1, -1), 4),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
            ]))
            bucket.append(tbl)
            bucket.append(Spacer(1, 4 * mm))
            return
        try:
            for f in _culture_flowables(item, r, ab_rows, content_width, order):
                bucket.append(f)
        except Exception as e:
            print(f'[culture_table] failed: {e}')
            import traceback; traceback.print_exc()

    def _collect_pcr_details(bucket, item, order_):
        # Hard gate: this function must only run for PCR / molecular tests
        _fmt = (getattr(getattr(item, 'test', None), 'result_format', '') or '').lower()
        if _fmt not in ('pcr', 'pcr_quant', 'molecular'):
            return
        from modules.results.models import Result
        r = Result.query.filter_by(order_item_id=item.id).first()
        tpl = None
        try:
            from modules.tests.models import PcrTemplate
            tpl = PcrTemplate.query.filter_by(test_id=item.test_id).first()
        except Exception:
            tpl = None

        def _pick(a, b):
            return _sanitize_para(a if a else b)

        specimen    = (r.specimen if r and r.specimen else item.sample_type) or None
        result_type = ((r.result_type or r.value) if r else item.result_value) or None
        viral_load  = r.viral_load_type if r else None
        interpretation = _pick(r.interpretation_html if r else None,
                               tpl.interpretation_html if tpl else None)
        methodology = _pick(r.method_html if r else None,
                            tpl.methodology_html if tpl else None)
        suggestion  = _pick(r.suggestion_html if r else None,
                            tpl.suggestion_html if tpl else None)
        comments    = _pick(r.comments_html if r else None,
                            tpl.comments_html if tpl else None)

        if not any([specimen, result_type, viral_load, interpretation,
                    methodology, suggestion, comments]):
            return

        body_style = ParagraphStyle('PcrBody', parent=styles['Normal'],
                                    fontSize=8, leading=10)
        head_style = ParagraphStyle('PcrHead', parent=styles['Normal'],
                                    fontSize=9, fontName='Helvetica-Bold')

        # --- MOLECULAR REPORT heading + test name ---
        mol_hdr_style = ParagraphStyle('MolHdr', parent=styles['Normal'],
                                       fontSize=11, fontName='Helvetica-Bold',
                                       textColor=colors.black)
        test_name_style = ParagraphStyle('MolTestName', parent=styles['Normal'],
                                         fontSize=10, fontName='Helvetica-Bold',
                                         textColor=colors.black)

        bucket.append(Spacer(1, 3 * mm))
        # Underlined header box like other sections — section titles with
        # Collection/Reporting dates stacked on the right, matching the
        # routine panel banners and culture/histopath headers.
        from ._shared_style import resolve_section_titles as _rst
        _mol_titles = _rst(getattr(item, 'test', None), default_label='MOLECULAR REPORT')
        try:
            from .base import _fmt_dt_pretty as _fdt_m, _reporting_dt as _rdt_m
            _mc = _fdt_m(getattr(order_, 'sample_collected_at', None)
                         or getattr(order_, 'created_at', None)) or '-'
            _mr = _fdt_m(_rdt_m(order_, [item])) or '-'
            _mol_dt_para = Paragraph(
                f'<b>Collection Date:</b> {_mc}<br/><b>Reporting Date:</b> {_mr}',
                ParagraphStyle('MolDt', parent=styles['Normal'], alignment=2,
                               fontSize=7, leading=9,
                               textColor=colors.HexColor('#495057')))
        except Exception:
            _mol_dt_para = None
        _mol_w = content_width if content_width else (170 * mm)
        for _mi, _mt in enumerate(_mol_titles):
            if _mi == 0 and _mol_dt_para is not None:
                _mol_hdr_tbl = Table(
                    [[Paragraph(_mt, mol_hdr_style), _mol_dt_para]],
                    colWidths=[_mol_w * 0.72, _mol_w * 0.28])
            else:
                _mol_hdr_tbl = Table([[Paragraph(_mt, mol_hdr_style)]],
                                     colWidths=[_mol_w])
            _mol_hdr_tbl.setStyle(TableStyle([
                ('LINEABOVE', (0, 0), (-1, 0), 1.2, primary),
                ('LINEBELOW', (0, 0), (-1, 0), 1.2, primary),
                ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
                ('LEFTPADDING', (0, 0), (-1, -1), 0),
                ('RIGHTPADDING', (0, 0), (-1, -1), 0),
                ('TOPPADDING', (0, 0), (-1, -1), 3),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 3),
            ]))
            bucket.append(_mol_hdr_tbl)
            bucket.append(Spacer(1, 1 * mm))
        bucket.append(Paragraph(item.test.name, test_name_style))

        # SPECIMEN / RESULT / VIRAL LOAD
        if specimen:
            bucket.append(Paragraph(f'<b>SPECIMEN:</b> {specimen}', body_style))
        if result_type:
            bucket.append(Paragraph(f'<b>RESULT:</b> {result_type}', body_style))
        if viral_load:
            bucket.append(Paragraph(f'<b>VIRAL LOAD:</b> {viral_load}', body_style))

        for label, body in [('Interpretation', interpretation),
                            ('Methodologies', methodology),
                            ('Suggestions', suggestion),
                            ('Comments', comments)]:
            fl = _pcr_flowables(body, body_style)
            if fl:
                bucket.append(Spacer(1, 2 * mm))
                bucket.append(HRFlowable(width='100%', thickness=0.4,
                                         color=colors.HexColor('#adb5bd')))
                bucket.append(Paragraph(f'<u><b>{label}:</b></u>', head_style))
                bucket.extend(fl)

    _iter_items = items_override if items_override is not None else order.top_level_items

    # Repeat counts live on Result.no_of_repeat — prefetch for all items
    _repeat_map = {}
    _notes_map = {}
    try:
        from modules.results.models import Result as _Res
        _rids = []
        for _i in _iter_items:
            if getattr(_i, 'id', None):
                _rids.append(_i.id)
            for _c in (getattr(_i, 'children', None) or []):
                if getattr(_c, 'id', None):
                    _rids.append(_c.id)
        _rids = list(set(_rids))
        if _rids:
            _res_rows = _Res.query.filter(_Res.order_item_id.in_(_rids)).all()
            _repeat_map = {
                r.order_item_id: r.no_of_repeat
                for r in _res_rows
                if r.no_of_repeat
            }
            _notes_map = {
                r.order_item_id: r.notes
                for r in _res_rows
                if r.notes
            }
    except Exception:
        _repeat_map = {}
        _notes_map = {}

    def _item_has_rep(it):
        """True when this top-level item (or a panel child) has repeat > 0."""
        iid = getattr(it, 'id', None)
        if iid and _repeat_map.get(iid):
            return True
        return any(_repeat_map.get(getattr(c, 'id', None))
                   for c in (getattr(it, 'children', None) or []))

    # ---- Group items by category in clinical/department order ----
    # Configured LabDepartment.code wins when the category name matches a
    # department; otherwise a clinical keyword rank, then name. Uncategorized
    # items always sort last.
    try:
        from modules.tests.models import LabDepartment as _LD
        _dept_code = {}
        for _d in _LD.query.all():
            _dept_code.setdefault(
                (_d.name or '').strip().lower(),
                _d.code if _d.code is not None else 9000)
    except Exception:
        _dept_code = {}

    _SEC_KEYWORDS = [
        ('hemato', 10), ('haemat', 10),
        ('bioch', 20),
        ('routine chem', 25), ('chem', 30),
        ('serolog', 40), ('immuno', 45),
        ('microb', 50),
        ('histo', 60),
        ('mol', 70), ('molec', 70),
    ]

    def _kw_rank(name):
        n = (name or '').lower()
        for kw, r in _SEC_KEYWORDS:
            if kw in n:
                return r
        return 90

    class _SectionMarker:
        __slots__ = ('name', 'test', 'has_children', 'children', 'result_value', 'report_name', 'report_name_mode')
        def __init__(self, name, report_name='', report_name_mode='C'):
            self.name = name
            self.report_name = report_name
            self.report_name_mode = report_name_mode
            self.test = None
            self.has_children = False
            self.children = []
            self.result_value = None

    def _cat_key(it):
        c = it.test.category_ref if getattr(it, 'test', None) else None
        if c is None:
            return (1, 0, '')
        dn = (c.name or '').strip().lower()
        code = _dept_code.get(dn)
        rank = code if code is not None else (500 + _kw_rank(dn))
        return (0, rank, dn)

    _sorted_items = sorted([i for i in _iter_items if getattr(i, 'test', None)],
                           key=_cat_key)

    _with_headers = []
    _last_cat = object()
    for _it in _sorted_items:
        _c = _it.test.category_ref if _it.test else None
        _cn = _c.name if _c else None
        if _cn != _last_cat:
            _last_cat = _cn
            if _cn:
                _with_headers.append(_SectionMarker(_cn, report_name=(getattr(_it.test, 'report_name', None) or ''), report_name_mode=(getattr(_it.test, 'report_name_mode', 'C') or 'C')))
        _with_headers.append(_it)

    _section_header_rows = []
    _section_hdr_row_indices = []
    _colhdr_rows = []
    _needs_colhdr = False  # default; will flip on for the first section
    _pending_sec_title = None   # title of the section awaiting its first printable item
    _last_sec_head = None       # title of the last section heading emitted

    _with_headers = list(_with_headers)
    for item in _with_headers:
        if isinstance(item, _SectionMarker):
            # Skip section if every item under it is PCR (they render standalone below)
            _idx = _with_headers.index(item)
            _upcoming = []
            for _x in _with_headers[_idx + 1:]:
                if isinstance(_x, _SectionMarker):
                    break
                _upcoming.append(_x)
            _has_printable = any(
                (i.test.result_format or '').lower() not in ('pcr', 'pcr_quant', 'molecular', 'culture', 'culture_sensitivity', 'histopath', 'histopathology', 'histo')
                for i in _upcoming if getattr(i, 'test', None)
            )
            if not _has_printable:
                continue

            # Section title row — skip MOLECULAR (handled inside PCR blocks)
            _is_molecular_section = (item.name or '').strip().upper() == 'MOLECULAR'
            if not _is_molecular_section:
                _mode = (item.report_name_mode or 'C').upper()
                _rn = (item.report_name or '').strip()
                _dept = (item.name or '').strip()
                _dept_title = (_dept.upper() + ' REPORT') if _dept else ''

                _sec_texts = []
                if _mode == 'A' and _rn:
                    _sec_texts = [_rn.upper()]
                elif _mode == 'B' and _dept_title:
                    _sec_texts = [_dept_title]
                elif _mode == 'C':
                    _sec_texts = ([_rn.upper()] if _rn else []) + ([_dept_title] if _dept_title else [])
                elif _mode != 'D' and _dept_title:
                    _sec_texts = [_dept_title]
                # The heading is emitted once, directly above this section's
                # first printable test — never dumped at the top of the report.
                _pending_sec_title = '<br/>'.join(_sec_texts) if _sec_texts else None

                # Do NOT print column headers here. Wait for the first item to print them
            # so that panels can print their own name above the columns.
            _needs_colhdr = True
            continue

        # Every top-level item (panel or standalone) prints its own gray
        # column-header row beneath its banner — batch reports contain
        # several items per section, each needing its own header.
        _needs_colhdr = True

        # Department heading: emitted once, directly above the first
        # printable test of each section. Uncategorized items get none.
        _item_cat = getattr(getattr(item, 'test', None), 'category_ref', None)
        _item_sec = _pending_sec_title if _item_cat is not None else None
        _need_sec_head = bool(_item_sec) and _item_sec != _last_sec_head

        if item.has_children:
            # Culture / PCR panels render via their dedicated block, not the numeric grid.
            _panel_fmt = (getattr(item.test, 'result_format', '') or '').lower()
            if _panel_fmt in ('culture', 'culture_sensitivity'):
                _collect_culture(notes_flowables, item, order)
                _last_test_id = item.test.id
                continue
            if _panel_fmt in ('pcr', 'pcr_quant', 'molecular'):
                _collect_pcr_details(notes_flowables, item, order)
                _last_test_id = item.test.id
                continue

            rep_panel = 1 if _item_has_rep(item) else 0
            nprev_p, dates_p = _prev_info_for(item)

            # Insert a gap row before this panel begins (unless it's the very first item)
            if _last_test_id is not None and _last_test_id != item.test.id:
                _gap = [Paragraph('', cell_style)] * (4 + nprev_p + rep_panel)
                data.append(_gap)
                _data_rep.append((rep_panel, nprev_p))
                _sep_rows.append(row_idx)
                row_idx += 1
            _last_test_id = item.test.id


            _panel_qual = _is_qualitative_panel(item, order)

            # Department heading row — first row of this section's first chunk
            if _need_sec_head:
                _hn = 2 if _panel_qual else (4 + nprev_p + rep_panel)
                data.append([Paragraph(_item_sec, dept_head_style)] +
                            [Paragraph('', cell_style)] * (_hn - 1))
                _data_rep.append((rep_panel, nprev_p))
                _section_header_rows.append(row_idx)
                row_idx += 1
                _last_sec_head = _item_sec

            # Banner: bold blue test name on the left, Collection/Reporting
            # dates stacked on the right — the single unified date placement
            # for every report (single-test and batch alike).
            _avail_w = content_width if content_width else (170 * mm)
            from .base import _fmt_dt_pretty as _fdt_banner, _reporting_dt as _rdt_banner
            _coll_lbl = _fdt_banner(
                getattr(order, 'sample_collected_at', None)
                or getattr(order, 'created_at', None)) or '-'
            _rep_lbl = _fdt_banner(_rdt_banner(order, [item])) or '-'
            _dates_cell = Paragraph(
                f'<b>Collection Date:</b> {_coll_lbl}<br/>'
                f'<b>Reporting Date:</b> {_rep_lbl}',
                ParagraphStyle('PanelBannerDates', parent=styles['Normal'],
                               alignment=2, fontSize=7, leading=9,
                               textColor=colors.HexColor('#495057')))
            _banner_tbl = Table(
                [[Paragraph('> ' + item.test.name, panel_header_style), _dates_cell]],
                colWidths=[(_avail_w - 10) * 0.60, (_avail_w - 10) * 0.40])
            _banner_tbl.setStyle(TableStyle([
                ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
                ('LEFTPADDING', (0, 0), (-1, -1), 0),
                ('RIGHTPADDING', (0, 0), (-1, -1), 0),
                ('TOPPADDING', (0, 0), (-1, -1), 0),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 0),
            ]))
            _banner_cell = _banner_tbl
            if _panel_qual:
                panel_cells = [
                    _banner_cell,
                    Paragraph('', cell_style),
                ]
            else:
                panel_cells = [_banner_cell]
                panel_cells += [Paragraph('', cell_style)] * (3 + nprev_p + rep_panel)
            data.append(panel_cells)
            _data_rep.append((rep_panel, nprev_p))
            _panel_row = row_idx
            row_idx += 1
            _banner_rows.add(_panel_row)
            if _panel_qual:
                _qual_rows.add(_panel_row)
                _qual_span_rows.add(_panel_row)
            else:
                _panel_rows.add(_panel_row)

            # Print column headers right below the panel name
            if '_needs_colhdr' in dir() and _needs_colhdr:
                if _panel_qual:
                    _colhdr = [
                        Paragraph('TEST', col_header_style_left),
                        Paragraph(_res_colhdr(_cur_date_lbl), col_header_style),
                    ]
                else:
                    _colhdr = [
                        Paragraph('TEST', col_header_style_left),
                        Paragraph('REFERENCE RANGE', col_header_style),
                        Paragraph('UNIT', col_header_style),
                        Paragraph(_res_colhdr(_cur_date_lbl), col_header_style),
                    ]
                    for _d in dates_p:
                        _colhdr.append(Paragraph(_res_colhdr(fmt_date(_d)), col_header_style))
                    if rep_panel:
                        _colhdr.append(Paragraph('REPEAT', col_header_style))
                data.append(_colhdr)
                _data_rep.append((rep_panel, nprev_p))
                _colhdr_rows.append(row_idx)
                if _panel_qual:
                    _qual_rows.add(row_idx)
                row_idx += 1
                _needs_colhdr = False

            # Group children by section — keep original order, group headings
            _seen = set()
            _ordered_sections = []
            for _ch in _sorted_children(item):
                _sec = (getattr(_ch.test, 'panel_section', None) or '').strip()
                if _sec not in _seen:
                    _seen.add(_sec)
                    _ordered_sections.append(_sec)

            section_hdr_style = ParagraphStyle(
                'PanelSectionHdr', parent=styles['Normal'], fontSize=9.5,
                fontName='Helvetica-Bold', textColor=colors.HexColor('#212529'),
            )

            for _sec in _ordered_sections:
                # Emit section header row (spans all columns)
                if _sec:
                    if _panel_qual:
                        _sh = [Paragraph(_sec, section_hdr_style), Paragraph('', cell_style)]
                    else:
                        _sh = [Paragraph(_sec, section_hdr_style)]
                        _sh += [Paragraph('', cell_style)] * (3 + nprev_p + rep_panel)
                    data.append(_sh)
                    _data_rep.append((rep_panel, nprev_p))
                    _section_hdr_row_indices.append(row_idx)
                    if _panel_qual:
                        _qual_rows.add(row_idx)
                        _qual_span_rows.add(row_idx)
                    row_idx += 1

                for child in [c for c in _sorted_children(item)
                              if (getattr(c.test, 'panel_section', None) or '').strip() == _sec]:
                    flag, _crit = _efo(child.test, child.result_value, order)
                    if flag == 'abnormal':
                        abnormal_rows.append(row_idx)
                        if _crit:
                            critical_rows.append(row_idx)

                    child_is_pcr = (child.test.result_format or '').lower() in ('pcr', 'pcr_quant', 'molecular')
                    if _panel_qual:
                        row = [
                            Paragraph(child.test.name, panel_sub_style),
                            Paragraph('', cell_ctr) if child_is_pcr else _result_cell(child.result_value, getattr(child, 'result_notes', None)),
                        ]
                    else:
                        row = [
                            Paragraph(child.test.name, panel_sub_style),
                            Paragraph('', cell_ctr) if child_is_pcr else _range_cell(_rrfo(child.test, order), child.result_value),
                            Paragraph('' if child_is_pcr else (child.test.unit or '-'), cell_ctr),
                            Paragraph('', cell_ctr) if child_is_pcr else _result_cell(child.result_value, getattr(child, 'result_notes', None)),
                        ]
                        for pv in prev_values_for(child.test.name, nprev_p):
                            row.append(Paragraph(pv or '-', cell_prev))
                        if rep_panel:
                            row.append(Paragraph(str(_repeat_map.get(child.id) or '-'), cell_ctr))
                    data.append(row)
                    _data_rep.append((rep_panel, nprev_p))
                    if _panel_qual:
                        _qual_rows.add(row_idx)
                    row_idx += 1
                    _collect_note(notes_flowables, child.test, order)
                    _child_fmt = (child.test.result_format or '').lower() if child.test else ''
                    if _child_fmt in ('pcr', 'pcr_quant', 'molecular'):
                        _collect_pcr_details(notes_flowables, child, order)
                    if _child_fmt in ('culture', 'culture_sensitivity'):
                        _collect_culture(notes_flowables, child, order)

            # Overall test remarks row at the bottom of the panel section
            _onotes = _notes_map.get(item.id)
            if _onotes:
                if _panel_qual:
                    data.append(_remarks_row(_onotes, 2))
                    _data_rep.append((rep_panel, nprev_p))
                    _qual_rows.add(row_idx)
                    _qual_span_rows.add(row_idx)
                else:
                    data.append(_remarks_row(_onotes, 4 + nprev_p + rep_panel))
                    _data_rep.append((rep_panel, nprev_p))
                    _qual_span_rows.add(row_idx)
                row_idx += 1
        else:
            flag, _crit = _efo(item.test, item.result_value, order)
            if flag == 'abnormal':
                abnormal_rows.append(row_idx)
                if _crit:
                    critical_rows.append(row_idx)

            is_pcr = (item.test.result_format or '').lower() in ('pcr', 'pcr_quant', 'molecular')
            is_culture = (item.test.result_format or '').lower() in ('culture', 'culture_sensitivity')
            is_histopath = (item.test.result_format or '').lower() in ('histopath', 'histopathology', 'histo')

            if is_culture:
                _collect_culture(notes_flowables, item, order)
            elif is_pcr:
                _collect_pcr_details(notes_flowables, item, order)
            elif is_histopath:
                _collect_histopath(notes_flowables, item, order, content_width)
            else:
                rep_item = 1 if _item_has_rep(item) else 0
                nprev_i, dates_i = _prev_info_for(item)
                # Spacing row between different tests
                if _last_test_id is not None and _last_test_id != item.test.id:
                    _sep = [Paragraph('', cell_style)] * (4 + nprev_i + rep_item)
                    data.append(_sep)
                    _data_rep.append((rep_item, nprev_i))
                    _sep_rows.append(row_idx)
                    row_idx += 1
                _last_test_id = item.test.id

                # Force a block break for every new test
                if _last_test_id is not None and _last_test_id != item.test.id:
                    _sep = [Paragraph('', cell_style)] * (4 + nprev_i + rep_item)
                    data.append(_sep)
                    _data_rep.append((rep_item, nprev_i))
                    _sep_rows.append(row_idx)
                    row_idx += 1
                _last_test_id = item.test.id

                # Department heading row — first row of this section's chunk
                if _need_sec_head:
                    _hn = 4 + nprev_i + rep_item
                    data.append([Paragraph(_item_sec, dept_head_style)] +
                                [Paragraph('', cell_style)] * (_hn - 1))
                    _data_rep.append((rep_item, nprev_i))
                    _section_header_rows.append(row_idx)
                    row_idx += 1
                    _last_sec_head = _item_sec

                # Standalone tests have no banner row — show this item's own
                # Collection/Reporting dates on a slim right-aligned row,
                # matching the panel-banner placement used everywhere else.
                from .base import _fmt_dt_pretty as _fdt_s, _reporting_dt as _rdt_s
                _sc = _fdt_s(getattr(order, 'sample_collected_at', None)
                             or getattr(order, 'created_at', None)) or '-'
                _sr = _fdt_s(_rdt_s(order, [item])) or '-'
                _dts = Paragraph(
                    f'Collection Date: {_sc} &nbsp;&nbsp; Reporting Date: {_sr}',
                    ParagraphStyle('ItemDatesLine', parent=styles['Normal'],
                                   alignment=2, fontSize=7, leading=9,
                                   textColor=colors.HexColor('#495057')))
                _drow = [_dts] + [Paragraph('', cell_style)] * (3 + nprev_i + rep_item)
                data.append(_drow)
                _data_rep.append((rep_item, nprev_i))
                _qual_span_rows.add(row_idx)
                _item_dates_rows.add(row_idx)
                row_idx += 1

                # Print column headers right before the first flat test row
                if '_needs_colhdr' in dir() and _needs_colhdr:
                    _colhdr = [
                        Paragraph('TEST', col_header_style_left),
                        Paragraph('REFERENCE RANGE', col_header_style),
                        Paragraph('UNIT', col_header_style),
                        Paragraph(_res_colhdr(_cur_date_lbl), col_header_style),
                    ]
                    for _d in dates_i:
                        _colhdr.append(Paragraph(_res_colhdr(fmt_date(_d)), col_header_style))
                    if rep_item:
                        _colhdr.append(Paragraph('REPEAT', col_header_style))
                    data.append(_colhdr)
                    _data_rep.append((rep_item, nprev_i))
                    _colhdr_rows.append(row_idx)
                    row_idx += 1
                    _needs_colhdr = False

                row = [
                    Paragraph(item.test.name, cell_bold),
                    _range_cell(_rrfo(item.test, order), item.result_value),
                    Paragraph(item.test.unit or '-', cell_ctr),
                    _result_cell(item.result_value, getattr(item, 'result_notes', None)),
                ]
                for pv in prev_values_for(item.test.name, nprev_i):
                    row.append(Paragraph(pv or '-', cell_prev))
                if rep_item:
                    row.append(Paragraph(str(_repeat_map.get(item.id) or '-'), cell_ctr))
                data.append(row)
                _data_rep.append((rep_item, nprev_i))
                row_idx += 1

                # Overall test remarks row under the standalone result
                _onotes = _notes_map.get(item.id)
                if _onotes:
                    data.append(_remarks_row(_onotes, 4 + nprev_i + rep_item))
                    _data_rep.append((rep_item, nprev_i))
                    _qual_span_rows.add(row_idx)
                    row_idx += 1
                _collect_note(notes_flowables, item.test, order)

    # Column widths — scale to fill the available content width.
    # Fallback to A4 content width (170mm) if not supplied.
    _avail = content_width if content_width else (170 * mm)
    # TEST | REF RANGE | UNIT | RESULT | prev1 | prev2 | ... [| REPEAT]
    # TEST is pinned at 25% of the FULL width; every other column
    # (REF RANGE, UNIT, RESULT, and each dated prev column) shares
    # the remaining 75% equally. REPEAT is appended per-block only
    # when that block's test actually has a repeat count.
    _test_w = _avail * 0.25

    def _widths_for(rp):
        rep_cnt, nprev_cnt = rp
        _cl = (_avail - _test_w) / (3 + nprev_cnt + rep_cnt)
        return [_test_w] + [_cl] * (3 + nprev_cnt + rep_cnt)
    _qual_col_widths = [_avail * 0.62, _avail * 0.38]

    # Department headings are emitted inline, once per section, directly
    # above that section's first test — there is no top summary block.
    _hdr_pre = []

    if len(data) <= 1:
        empty = Table([['']], colWidths=[1])
        empty.setStyle(TableStyle([
            ('TOPPADDING', (0, 0), (-1, -1), 0),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 0),
            ('LEFTPADDING', (0, 0), (-1, -1), 0),
            ('RIGHTPADDING', (0, 0), (-1, -1), 0),
        ]))
        # For culture / PCR tests, data[] is empty but notes_flowables holds the report body.
        # Return an empty table + those flowables so the caller renders them.
        return ((_hdr_pre + [empty]) if _hdr_pre else empty), notes_flowables, len(abnormal_rows), len(critical_rows)

    # --- SPLIT INTO SEPARATE BLOCKS (one per test) ---
    # Build a set of "first row of a new test" indices:
    # only result rows that follow a section-header block or a previous test's last row.
    if _sep_rows:
        blocks = []
        start_idx = 0
        for sep_idx in _sep_rows:
            # Build a table up to the separator row
            chunk_data = data[start_idx:sep_idx]
            if chunk_data:
                _chunk_is_qual = any(i in _qual_rows for i in range(start_idx, sep_idx))
                _chunk_widths = (_qual_col_widths if _chunk_is_qual
                                 else _widths_for(_data_rep[start_idx]))
                t = Table(chunk_data, colWidths=_chunk_widths, repeatRows=0)
                zebra_cmds = [('VALIGN', (0, 0), (-1, -1), 'MIDDLE')]
                for _i in range(len(chunk_data)):
                    if _i % 2 == 1:
                        zebra_cmds.append(('BACKGROUND', (0, _i), (-1, _i), colors.HexColor('#f8f9fa')))
                zebra_cmds.extend([
                    ('LINEBELOW', (0, 0), (-1, -1), 0.4, colors.HexColor('#dee2e6')),
                ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#f8f9fa')), # Header row background
                    ('BOX', (0, 0), (-1, -1), 0.5, colors.HexColor('#adb5bd')),
                    ('ROUNDEDCORNERS', [8, 8, 8, 8]),
                    ('LEFTPADDING', (0, 0), (-1, -1), 5),
                    ('RIGHTPADDING', (0, 0), (-1, -1), 5),
                    ('TOPPADDING', (0, 0), (-1, -1), 3),
                    ('BOTTOMPADDING', (0, 0), (-1, -1), 3),
                ])
                for _r in _section_header_rows:
                    if start_idx <= _r < sep_idx:
                        local_r = _r - start_idx
                        zebra_cmds.extend([
                            ('BACKGROUND', (0, local_r), (-1, local_r), colors.white),
                            ('SPAN', (0, local_r), (-1, local_r)),
                            ('LINEABOVE', (0, local_r), (-1, local_r), 1.0, colors.HexColor('#adb5bd')),
                            ('LINEBELOW', (0, local_r), (-1, local_r), 0.8, colors.HexColor('#adb5bd')),
                        ])
                for _r in _qual_span_rows:
                    if start_idx <= _r < sep_idx:
                        local_r = _r - start_idx
                        zebra_cmds.append(('SPAN', (0, local_r), (-1, local_r)))
                for _r in _colhdr_rows:
                    if start_idx <= _r < sep_idx:
                        local_r = _r - start_idx
                        zebra_cmds.append(('BACKGROUND', (0, local_r), (-1, local_r), colors.HexColor('#dee2e6')))
                        zebra_cmds.append(('TOPPADDING', (0, local_r), (-1, local_r), 1))
                for _r in _panel_rows:
                    if start_idx <= _r < sep_idx:
                        local_r = _r - start_idx
                        zebra_cmds.append(('SPAN', (0, local_r), (-1, local_r)))
                        zebra_cmds.append(('BACKGROUND', (0, local_r), (-1, local_r), colors.HexColor('#dbeafe')))
                        zebra_cmds.append(('LINEBELOW', (0, local_r), (-1, local_r), 0.8, colors.HexColor('#adb5bd')))
                for _r in _banner_rows:
                    if start_idx <= _r < sep_idx:
                        _lr = _r - start_idx
                        zebra_cmds.append(('BACKGROUND', (0, _lr), (-1, _lr), colors.HexColor('#dbeafe')))
                        zebra_cmds.append(('LINEBELOW', (0, _lr), (-1, _lr), 0.8, colors.HexColor('#adb5bd')))
                        zebra_cmds.append(('TOPPADDING', (0, _lr), (-1, _lr), 1))
                for _r in _item_dates_rows:
                    if start_idx <= _r < sep_idx:
                        _lr = _r - start_idx
                        zebra_cmds.append(('TOPPADDING', (0, _lr), (-1, _lr), 1))
                        zebra_cmds.append(('BOTTOMPADDING', (0, _lr), (-1, _lr), 1))
                _res_col = 1 if _chunk_is_qual else 3
                for _r in abnormal_rows:
                    if start_idx <= _r < sep_idx:
                        _lr = _r - start_idx
                        zebra_cmds.append(('BACKGROUND', (0, _lr), (-1, _lr), colors.HexColor('#f8d7da')))
                        zebra_cmds.append(('TEXTCOLOR', (_res_col, _lr), (_res_col, _lr), colors.HexColor('#b02a37')))
                for _r in critical_rows:
                    if start_idx <= _r < sep_idx:
                        _lr = _r - start_idx
                        zebra_cmds.append(('BACKGROUND', (0, _lr), (-1, _lr), colors.HexColor('#f5b7b1')))
                        zebra_cmds.append(('TEXTCOLOR', (_res_col, _lr), (_res_col, _lr), colors.HexColor('#7f1d1d')))
                t.setStyle(TableStyle(zebra_cmds))
                # A chunk opening with a department heading always starts
                # on a fresh page — the canvas-drawn continuation header
                # (letterhead + patient box) appears above it automatically.
                if start_idx in _section_header_rows and blocks:
                    blocks.append(PageBreak())
                blocks.append(t)
                blocks.append(Spacer(1, 25))
            start_idx = sep_idx + 1

        # Last block
        chunk_data = data[start_idx:]
        if chunk_data:
            _chunk_is_qual = any(i in _qual_rows for i in range(start_idx, len(data)))
            _chunk_widths = (_qual_col_widths if _chunk_is_qual
                             else _widths_for(_data_rep[start_idx]))
            t = Table(chunk_data, colWidths=_chunk_widths, repeatRows=0)
            zebra_cmds = [('VALIGN', (0, 0), (-1, -1), 'MIDDLE')]
            for _i in range(len(chunk_data)):
                if _i % 2 == 1:
                    zebra_cmds.append(('BACKGROUND', (0, _i), (-1, _i), colors.HexColor('#f8f9fa')))
            zebra_cmds.extend([
                ('LINEBELOW', (0, 0), (-1, -1), 0.4, colors.HexColor('#dee2e6')),
                ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#f8f9fa')), # Header row background
                ('BOX', (0, 0), (-1, -1), 0.5, colors.HexColor('#adb5bd')),
                ('ROUNDEDCORNERS', [8, 8, 8, 8]),
                ('LEFTPADDING', (0, 0), (-1, -1), 5),
                ('RIGHTPADDING', (0, 0), (-1, -1), 5),
                ('TOPPADDING', (0, 0), (-1, -1), 3),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 3),
            ])
            for _r in _section_header_rows:
                if start_idx <= _r:
                    local_r = _r - start_idx
                    zebra_cmds.extend([
                        ('BACKGROUND', (0, local_r), (-1, local_r), colors.white),
                        ('SPAN', (0, local_r), (-1, local_r)),
                        ('LINEABOVE', (0, local_r), (-1, local_r), 1.0, colors.HexColor('#adb5bd')),
                        ('LINEBELOW', (0, local_r), (-1, local_r), 0.8, colors.HexColor('#adb5bd')),
                    ])
            for _r in _qual_span_rows:
                if start_idx <= _r:
                    local_r = _r - start_idx
                    zebra_cmds.append(('SPAN', (0, local_r), (-1, local_r)))
            for _r in _colhdr_rows:
                if start_idx <= _r < len(data):
                    local_r = _r - start_idx
                    zebra_cmds.append(('BACKGROUND', (0, local_r), (-1, local_r), colors.HexColor('#dee2e6')))
                    zebra_cmds.append(('TOPPADDING', (0, local_r), (-1, local_r), 1))
            for _r in _panel_rows:
                if start_idx <= _r < len(data):
                    local_r = _r - start_idx
                    zebra_cmds.append(('SPAN', (0, local_r), (-1, local_r)))
                    zebra_cmds.append(('BACKGROUND', (0, local_r), (-1, local_r), colors.HexColor('#dbeafe')))
                    zebra_cmds.append(('LINEBELOW', (0, local_r), (-1, local_r), 0.8, colors.HexColor('#adb5bd')))
            for _r in _banner_rows:
                if start_idx <= _r < len(data):
                    _lr = _r - start_idx
                    zebra_cmds.append(('BACKGROUND', (0, _lr), (-1, _lr), colors.HexColor('#dbeafe')))
                    zebra_cmds.append(('LINEBELOW', (0, _lr), (-1, _lr), 0.8, colors.HexColor('#adb5bd')))
                    zebra_cmds.append(('TOPPADDING', (0, _lr), (-1, _lr), 1))
            for _r in _item_dates_rows:
                if start_idx <= _r < len(data):
                    _lr = _r - start_idx
                    zebra_cmds.append(('TOPPADDING', (0, _lr), (-1, _lr), 1))
                    zebra_cmds.append(('BOTTOMPADDING', (0, _lr), (-1, _lr), 1))
            _res_col = 1 if _chunk_is_qual else 3
            for _r in abnormal_rows:
                if start_idx <= _r:
                    _lr = _r - start_idx
                    zebra_cmds.append(('BACKGROUND', (0, _lr), (-1, _lr), colors.HexColor('#f8d7da')))
                    zebra_cmds.append(('TEXTCOLOR', (_res_col, _lr), (_res_col, _lr), colors.HexColor('#b02a37')))
            for _r in critical_rows:
                if start_idx <= _r:
                    _lr = _r - start_idx
                    zebra_cmds.append(('BACKGROUND', (0, _lr), (-1, _lr), colors.HexColor('#f5b7b1')))
                    zebra_cmds.append(('TEXTCOLOR', (_res_col, _lr), (_res_col, _lr), colors.HexColor('#7f1d1d')))
            t.setStyle(TableStyle(zebra_cmds))
            if start_idx in _section_header_rows and blocks:
                blocks.append(PageBreak())
            blocks.append(t)

        return ((_hdr_pre + blocks) if _hdr_pre else blocks), notes_flowables, len(abnormal_rows), len(critical_rows)

    # Fallback if no separators were found (just one block)
    _fallback_is_qual = _qual_rows and len(_qual_rows) == len(data)
    _fb_rep = 0 if _fallback_is_qual else (1 if any(r for r, _n in _data_rep) else 0)
    _fb_nprev = (max((n for _r, n in _data_rep), default=n_prev)
                 if not _fallback_is_qual else 0)
    _fb_ncols = 2 if _fallback_is_qual else 4 + _fb_nprev + _fb_rep
    for _row in data:
        while len(_row) < _fb_ncols:
            _row.append(Paragraph('', cell_ctr))
    _fallback_widths = (_qual_col_widths if _fallback_is_qual
                        else _widths_for((_fb_rep, _fb_nprev)))
    t = Table(data, colWidths=_fallback_widths, repeatRows=0)

    style = [
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('LINEBELOW', (0, 0), (-1, -1), 0.4, colors.HexColor('#dee2e6')),
        ('BOX', (0, 0), (-1, -1), 0.5, colors.HexColor('#adb5bd')), # Outer border
        ('ROUNDEDCORNERS', [8, 8, 8, 8]),
        ('LEFTPADDING', (0, 0), (-1, -1), 5),
        ('RIGHTPADDING', (0, 0), (-1, -1), 5),
        ('TOPPADDING', (0, 0), (-1, -1), 3),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 3),
    ]

    # Section title rows: black underline above + below, full span
    # Per-test separators: 60pt blank gap with no borders
    for _r in _sep_rows:
        style.append(('SPAN', (0, _r), (-1, _r)))
        style.append(('BACKGROUND', (0, _r), (-1, _r), colors.white))
        style.append(('LINEBELOW', (0, _r), (-1, _r), 0, colors.white))
        style.append(('LINEABOVE', (0, _r), (-1, _r), 0, colors.white))
        style.append(('INNERGRID', (0, _r), (-1, _r), 0, colors.white))
        style.append(('TOPPADDING', (0, _r), (-1, _r), 0))
        style.append(('BOTTOMPADDING', (0, _r), (-1, _r), 60))

    for _r in _section_header_rows:
        # Thick separator ABOVE section header (marks boundary of previous test)
        style.append(('LINEABOVE', (0, _r), (-1, _r), 1.0, colors.HexColor('#adb5bd')))
        style.append(('LINEBELOW', (0, _r), (-1, _r), 0.8, colors.HexColor('#adb5bd')))
        style.append(('BACKGROUND', (0, _r), (-1, _r), colors.white))
        style.append(('SPAN', (0, _r), (-1, _r)))

    for _r in _qual_span_rows:
        if _r in _section_hdr_row_indices:
            continue
        style.append(('SPAN', (0, _r), (-1, _r)))

    for _r in _panel_rows:
        style.append(('SPAN', (0, _r), (-1, _r)))
        style.append(('LINEBELOW', (0, _r), (-1, _r), 0.8, colors.HexColor('#adb5bd')))

    # Panel sub-section header rows (grey background, spans all columns)
    for _r in _section_hdr_row_indices:
        style.append(('SPAN', (0, _r), (-1, _r)))
        style.append(('BACKGROUND', (0, _r), (-1, _r), colors.HexColor('#dee2e6')))
        style.append(('LINEBELOW', (0, _r), (-1, _r), 0.5, colors.HexColor('#adb5bd')))

    # Column header rows: thin underline below + soft gray background
    for _r in _colhdr_rows:
        style.append(('LINEBELOW', (0, _r), (-1, _r), 0.6, colors.HexColor('#adb5bd')))
        style.append(('BACKGROUND', (0, _r), (-1, _r), colors.HexColor('#dee2e6')))
        style.append(('TOPPADDING', (0, _r), (-1, _r), 1))

    # Panel header rows (blue)
    for _r in _banner_rows:
        style.append(('BACKGROUND', (0, _r), (-1, _r), colors.HexColor('#dbeafe')))
        style.append(('LINEBELOW', (0, _r), (-1, _r), 0.8, colors.HexColor('#adb5bd')))
        style.append(('TOPPADDING', (0, _r), (-1, _r), 1))

    # Slim per-item dates rows (batch standalone tests)
    for _r in _item_dates_rows:
        style.append(('TOPPADDING', (0, _r), (-1, _r), 1))
        style.append(('BOTTOMPADDING', (0, _r), (-1, _r), 1))

    # Abnormal rows (light pink) — RESULT column is index 3 in the
    # quantitative layout (TEST, REF RANGE, UNIT, RESULT) and index 1 in
    # the 2-column qualitative layout (TEST, RESULT).
    _res_col = 1 if _fallback_is_qual else 3
    for r in abnormal_rows:
        style.append(('BACKGROUND', (0, r), (-1, r), colors.HexColor('#f8d7da')))
        style.append(('TEXTCOLOR', (_res_col, r), (_res_col, r), colors.HexColor('#b02a37')))

    # Critical rows
    for r in critical_rows:
        style.append(('BACKGROUND', (0, r), (-1, r), colors.HexColor('#f5b7b1')))
        style.append(('TEXTCOLOR', (_res_col, r), (_res_col, r), colors.HexColor('#7f1d1d')))

    for r in notes_row_indices:
        style.append(('LINEABOVE', (0, r), (-1, r), 0, colors.white))
        style.append(('LINEBELOW', (0, r), (-1, r), 0, colors.white))
        style.append(('LINEBEFORE', (0, r), (0, r), 0, colors.white))
        style.append(('LINEAFTER', (-1, r), (-1, r), 0, colors.white))
        style.append(('BACKGROUND', (0, r), (-1, r), colors.white))

    t.setStyle(TableStyle(style))
    return (_hdr_pre + [t]), notes_flowables, len(abnormal_rows), len(critical_rows)


def _pcr_section(item, order, content_width=None):
    """Full-page MOLECULAR DIAGNOSTIC SECTION for a single PCR test.
    Returns (Table, [], 0, 0) matching the _results_table signature.
    """
    import re as _re

    lab = _get_lab()
    primary = _hex(lab['primary_color'])
    styles = getSampleStyleSheet()

    title_style = ParagraphStyle('PcrTitle', parent=styles['Normal'],
                                 fontSize=13, fontName='Helvetica-Bold',
                                 textColor=colors.black)
    band_style = ParagraphStyle('PcrBand', parent=styles['Normal'],
                                fontSize=12, fontName='Helvetica-Bold',
                                textColor=colors.black)
    kv_label = ParagraphStyle('PcrKv', parent=styles['Normal'],
                              fontSize=11, fontName='Helvetica-Bold')
    kv_val = ParagraphStyle('PcrKvVal', parent=styles['Normal'], fontSize=11)
    section_head = ParagraphStyle('PcrSec', parent=styles['Normal'],
                                  fontSize=11, fontName='Helvetica-Bold',
                                  textColor=colors.black)
    body_style = ParagraphStyle('PcrBody', parent=styles['Normal'],
                                fontSize=10, leading=13)

    from modules.results.models import Result
    r = Result.query.filter_by(order_item_id=item.id).first()
    tpl = None
    try:
        from modules.tests.models import PcrTemplate
        tpl = PcrTemplate.query.filter_by(test_id=item.test_id).first()
    except Exception:
        tpl = None

    def _pick(a, b):
        return a if a else b

    specimen    = (r.specimen if r and r.specimen else item.sample_type) or None
    result_type = ((r.result_type or r.value) if r else item.result_value) or None
    viral_load  = r.viral_load_type if r else None
    interpretation = _pick(r.interpretation_html if r else None,
                           tpl.interpretation_html if tpl else None)
    methodology = _pick(r.method_html if r else None,
                        tpl.methodology_html if tpl else None)
    comments    = _pick(r.comments_html if r else None,
                        tpl.comments_html if tpl else None)
    suggestion  = _pick(r.suggestion_html if r else None,
                        tpl.suggestion_html if tpl else None)

    page_w = content_width if content_width else (170 * mm)

    from datetime import datetime
    def _fmt_dt(dt):
        from .base import _fmt_dt_pretty
        return _fmt_dt_pretty(dt) or '-'

    from .base import _reporting_dt as _rdt
    _dt_para = Paragraph(f'<b>Collection Date:</b> {_fmt_dt(order.created_at)}<br/><b>Reporting Date:</b> {_fmt_dt(_rdt(order, [item]))}', ParagraphStyle('DtRight', parent=styles['Normal'], alignment=2, fontSize=7, leading=9))
    
    _band_label = item.test.report_name or item.test.name
    _boxed_style = ParagraphStyle('BoxedName', parent=styles['Normal'], fontSize=12, fontName='Helvetica-Bold', leading=15)
    
    _title_txt = 'MOLECULAR DIAGNOSTIC SECTION'
    _header_rows = [
        ['', Paragraph(_title_txt, band_style), _dt_para],
        [Paragraph(f'<b>{_band_label}</b>', _boxed_style), '', '']
    ]

    from ._shared_style import centered_title_col_widths as _ctw
    band_tbl = Table(_header_rows, colWidths=_ctw(_title_txt, page_w))
    band_tbl.setStyle(TableStyle([
        ('SPAN', (0, 1), (-1, 1)),
        ('BOX', (0, 1), (-1, 1), 1, primary),
        ('LINEBELOW', (0, 0), (-1, 0), 0.6, colors.HexColor('#adb5bd')),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('LEFTPADDING', (0, 0), (-1, -1), 6),
        ('RIGHTPADDING', (0, 0), (-1, -1), 6),
        ('TOPPADDING', (0, 0), (-1, -1), 2),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
        ('LEFTPADDING', (0, 0), (0, 0), 0),
        ('LEFTPADDING', (1, 0), (1, 0), 0),
        ('RIGHTPADDING', (1, 0), (1, 0), 0),
    ]))
    title_para = Spacer(1, 0.5 * mm)

    kv_rows = []
    for label, val in [('SPECIMEN:', specimen),
                       ('RESULT:', result_type),
                       ('VIRAL LOAD:', viral_load)]:
        if val:
            kv_rows.append([
                Paragraph(f'<b>{label}</b>', kv_label),
                Paragraph(str(val), kv_val),
            ])
    # If no specimen / result / viral load was entered, show a pending notice
    if kv_rows:
        kv_tbl = Table(kv_rows, colWidths=[page_w * 38 / 170, page_w * 132 / 170])
        kv_tbl.setStyle(TableStyle([
            ('VALIGN', (0, 0), (-1, -1), 'TOP'),
            ('LEFTPADDING', (0, 0), (-1, -1), 0),
            ('RIGHTPADDING', (0, 0), (-1, -1), 0),
            ('TOPPADDING', (0, 0), (-1, -1), 2),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 2),
        ]))
        flow = [title_para, band_tbl, kv_tbl]
    else:
        # No result entered — render a pending notice under the band title
        pending_style = ParagraphStyle(
            'PendingPcr', parent=styles['Normal'],
            fontSize=12, textColor=colors.HexColor('#6c757d'),
            leftIndent=8, spaceBefore=6,
        )
        pending_para = Paragraph(
            f'<i>{item.test.name} — results pending (no specimen/result entered yet).</i>',
            pending_style,
        )
        flow = [title_para, band_tbl, pending_para]

    def _section(title, body_html):
        fl = _pcr_flowables(body_html, body_style)
        if not fl:
            return
        flow.append(Spacer(1, 4 * mm))
        flow.append(HRFlowable(width='100%', thickness=0.8,
                               color=primary,
                               spaceBefore=1, spaceAfter=2))
        flow.append(Paragraph(f'<u><b>{title}:</b></u>', section_head))
        flow.append(Spacer(1, 1.5 * mm))
        flow.extend(fl)
        flow.append(Spacer(1, 3 * mm))

    _section('Interpretation', interpretation)
    _section('Methodologies', methodology)
    _section('Suggestions', suggestion)
    _section('Comments', comments)

    empty = Table([['']], colWidths=[1])
    empty.setStyle(TableStyle([
        ('TOPPADDING', (0, 0), (-1, -1), 0),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 0),
        ('LEFTPADDING', (0, 0), (-1, -1), 0),
        ('RIGHTPADDING', (0, 0), (-1, -1), 0),
    ]))
    return empty, flow, 0, 0
