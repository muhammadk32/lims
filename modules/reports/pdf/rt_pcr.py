"""PCR / molecular report rendering.

Converts TinyMCE-style HTML into ReportLab flowables (paragraphs, lists,
tables, rules) and builds the full-page MOLECULAR DIAGNOSTIC SECTION.
"""
import re
from html.parser import HTMLParser
from html import escape as _html_escape

from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, Table, TableStyle, HRFlowable, Spacer

from .branding import _get_lab, _hex
from .rt_helpers import _norm_pdf_color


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
    footnote_style = ParagraphStyle('PcrFootnote', parent=styles['Normal'],
                                    fontSize=8.5, leading=11,
                                    textColor=colors.HexColor('#495057'),
                                    leftIndent=12, spaceBefore=1)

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

    def _plain_section(title, html):
        flow.append(Spacer(1, 4 * mm))
        flow.append(HRFlowable(width='100%', thickness=0.8,
                               color=primary,
                               spaceBefore=1, spaceAfter=2))
        flow.append(Paragraph(f'<u><b>{title}:</b></u>', section_head))
        flow.append(Spacer(1, 1.5 * mm))
        flow.append(Paragraph(html, footnote_style))
        flow.append(Spacer(1, 3 * mm))

    _section('Interpretation', interpretation)
    _section('Methodologies', methodology)
    _section('Suggestions', suggestion)
    _section('Comments', comments)

    test = getattr(item, 'test', None)

    def _fn_html(text):
        return (_html_escape(str(text or ''), quote=False)
                .replace('\r\n', '\n').replace('\r', '\n')
                .replace('\n', '<br/>'))

    from .rt_helpers import footnote_blocks_for, footnote_paragraphs
    _fn_paras = footnote_paragraphs(
        footnote_blocks_for(test), footnote_style) if test else []
    if _fn_paras:
        flow.append(Spacer(1, 4 * mm))
        flow.append(HRFlowable(width='100%', thickness=0.8,
                               color=primary,
                               spaceBefore=1, spaceAfter=2))
        flow.append(Paragraph('<u><b>Report Footnotes:</b></u>', section_head))
        flow.append(Spacer(1, 1.5 * mm))
        flow.extend(_fn_paras)
        flow.append(Spacer(1, 3 * mm))

    cat = getattr(test, 'category_ref', None)
    cat_note = (getattr(cat, 'report_note', '') or '').strip() if cat else ''
    if cat_note and getattr(cat, 'report_note_apply_all', False):
        _plain_section('Department Note', _fn_html(cat_note))

    empty = Table([['']], colWidths=[1])
    empty.setStyle(TableStyle([
        ('TOPPADDING', (0, 0), (-1, -1), 0),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 0),
        ('LEFTPADDING', (0, 0), (-1, -1), 0),
        ('RIGHTPADDING', (0, 0), (-1, -1), 0),
    ]))
    return empty, flow, 0, 0
