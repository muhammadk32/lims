"""Graphical (clinical-chemistry style) result block for the PDF report.

Mirrors modules/reports/graph.py + results/_graph_block.html: a 3-column
block — test info / range chart / large result callout — drawn with
ReportLab primitives so it prints crisply.
"""
from xml.sax.saxutils import escape as _esc

from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    Flowable, Table, TableStyle, Paragraph, Spacer,
)

from modules.reports.graph import _fmt

_GRAY_LINE = colors.HexColor('#6B7280')
_GRAY_TEXT = colors.HexColor('#374151')


def _frac(v, gp):
    return (v - gp['axis_min']) / gp['span']


class _ChartFlowable(Flowable):
    """Y-axis tick chart: dashed reference limits + black result marker."""

    def __init__(self, gp, height=88):
        super().__init__()
        self.gp = gp
        self.height = height

    def wrap(self, aw, ah):
        self.width = aw
        return (aw, self.height)

    def draw(self):
        c = self.canv
        gp = self.gp
        w, h = self.width, self.height

        tr = gp.get('trend') or {}
        tpts = list(tr.get('points') or [])
        tdates = list(tr.get('dates') or [])
        has_trend = bool(tpts)

        x0, x1 = 30.0, w - 4.0
        bot, top = (16.0 if has_trend else 8.0), h - 6.0
        pw, ph = x1 - x0, top - bot

        def y_of(f):
            return bot + f * ph

        # plot background + frame
        c.setFillColor(colors.white)
        c.rect(x0, bot, pw, ph, fill=1, stroke=0)
        c.setStrokeColor(_GRAY_LINE)
        c.setLineWidth(0.7)
        c.rect(x0, bot, pw, ph, fill=0, stroke=1)

        # gridlines + black y tick labels
        c.setFont('Helvetica', 6.8)
        c.setFillColor(colors.HexColor('#111827'))
        for tv, tl in zip(gp['ticks'], gp['tick_labels']):
            gy = y_of(_frac(tv, gp))
            c.setStrokeColor(colors.HexColor('#D1D5DB'))
            c.setLineWidth(0.6)
            c.line(x0, gy, x1, gy)
            c.drawRightString(x0 - 4, gy - 2.4, tl)

        # dashed black reference-limit boundary lines + edge labels
        c.setFont('Helvetica', 6.3)
        c.setFillColor(colors.HexColor('#374151'))
        for rval, rlabel, prefer in (
                (gp.get('ref_lo'),
                 f'Low Limit: {_fmt(gp.get("ref_lo"))}', 'below'),
                (gp.get('ref_hi'),
                 f'High Limit: {_fmt(gp.get("ref_hi"))}', 'above')):
            if rval is None:
                continue
            ry = y_of(_frac(rval, gp))
            c.setStrokeColor(colors.HexColor('#374151'))
            c.setLineWidth(1.0)
            c.setDash(3, 2)
            c.line(x0, ry, x1, ry)
            c.setDash()
            if prefer == 'below':
                ly = ry - 7 if ry - 11 >= bot else ry + 7
            else:
                ly = ry + 7 if ry + 11 <= top else ry - 7
            c.drawRightString(x1 - 3, ly, rlabel)

        # longitudinal trend — polyline + markers across the X axis
        coords = []
        if has_trend:
            n = len(tpts)

            def x_of(i):
                return x0 + (i * pw / (n - 1) if n > 1 else pw / 2)

            def yv(v):
                return y_of(max(0.0, min(1.0, _frac(v, gp))))

            coords = [(x_of(i), yv(v)) for i, v in enumerate(tpts)]
            if n > 1:
                c.setStrokeColor(colors.HexColor('#1E3A8A'))
                c.setLineWidth(1.3)
                for i in range(n - 1):
                    c.line(coords[i][0], coords[i][1],
                           coords[i + 1][0], coords[i + 1][1])
            for i, (px, py) in enumerate(coords):
                if i == n - 1:
                    c.setFillColor(colors.HexColor('#1E3A8A'))
                    c.circle(px, py, 2.4, stroke=0, fill=1)
                else:
                    c.setFillColor(colors.white)
                    c.setStrokeColor(colors.HexColor('#1E3A8A'))
                    c.setLineWidth(0.9)
                    c.circle(px, py, 1.9, stroke=1, fill=1)
            # x-axis date labels beneath each point
            c.setFont('Helvetica', 5.6)
            c.setFillColor(_GRAY_TEXT)
            for i, (px, _py) in enumerate(coords):
                if i < len(tdates) and tdates[i]:
                    c.drawCentredString(px, bot - 9, str(tdates[i]))

        # patient result — solid bold black line + centered white pill
        ry = y_of(gp['badge_frac'])
        c.setStrokeColor(colors.black)
        c.setLineWidth(1.6)
        c.line(x0, ry, x1, ry)
        pill_w, pill_h = 34.0, 11.0
        pcx = coords[-1][0] if coords else (x0 + x1) / 2
        pcx = max(x0 + pill_w / 2 + 2, min(x1 - pill_w / 2 - 2, pcx))
        c.setFillColor(colors.white)
        c.setStrokeColor(colors.black)
        c.setLineWidth(1.0)
        c.roundRect(pcx - pill_w / 2, ry - pill_h / 2, pill_w, pill_h,
                    2, fill=1, stroke=1)
        c.setFillColor(colors.black)
        c.setFont('Helvetica-Bold', 8)
        c.drawCentredString(pcx, ry - 2.8, gp['value_text'])


def _nl(text):
    return _esc(str(text)).replace('\n', '<br/>')


def graph_block_flowable(gp, order, width):
    """Full-width 3-column graphical block as a single Table flowable."""
    styles = getSampleStyleSheet()
    w = width or (170 * mm)
    lw, cw, rw = w * 0.38, w * 0.40, w * 0.22

    name_st = ParagraphStyle('GName', fontName='Helvetica-Bold',
                             fontSize=10, leading=12, textColor=colors.black)
    desc_st = ParagraphStyle('GDesc', fontName='Helvetica', fontSize=8,
                             leading=10, textColor=colors.HexColor('#4B5563'))
    ref_st = ParagraphStyle('GRef', fontName='Helvetica-Bold', fontSize=8,
                            leading=10, textColor=_GRAY_TEXT, spaceBefore=3)
    meta_st = ParagraphStyle('GMeta', fontName='Helvetica-Bold', fontSize=7.5,
                             leading=9, alignment=1, textColor=_GRAY_TEXT)
    leg_st = ParagraphStyle('GLeg', fontName='Helvetica-Bold', fontSize=7.5,
                            leading=9, alignment=1,
                            textColor=colors.HexColor('#1E3A8A'))
    val_st = ParagraphStyle('GVal', fontName='Helvetica-Bold', fontSize=26,
                            leading=30, alignment=2, textColor=colors.black)
    stat_st = ParagraphStyle('GStat', fontName='Helvetica-Bold', fontSize=10,
                             leading=12, alignment=2, textColor=colors.black)

    rline_st = ParagraphStyle('GRLine', fontName='Helvetica', fontSize=7.2,
                              leading=9, textColor=_GRAY_TEXT)

    # ---- left: name / clinical description / reference note / ranges ----
    left = [Paragraph(_esc(gp['name']), name_st)]
    if gp['desc']:
        left.append(Paragraph(_nl(gp['desc']), desc_st))
    if gp['refnote']:
        left.append(Paragraph(_nl(gp['refnote']), ref_st))
    for rl in (gp.get('range_lines') or []):
        left.append(Paragraph(_esc(rl), rline_st))

    # ---- center: chart + order/date meta + range legend ----
    meta_txt = gp['order_code'] or ''
    if gp['report_date']:
        meta_txt += ('  ·  ' if meta_txt else '') + gp['report_date']
    center = [_ChartFlowable(gp, 86)]
    if meta_txt:
        center += [Spacer(1, 1.5 * mm), Paragraph(_esc(meta_txt), meta_st)]

    legend = gp.get('legend') or []
    if legend:
        leg_txt = ' &nbsp;|&nbsp; '.join(_esc(l['label']) for l in legend)
        center += [Spacer(1, 1 * mm),
                   Paragraph(leg_txt, leg_st)]
    center += [Spacer(1, 1 * mm)]

    # ---- right: large result callout ----
    unit_html = (f'<font size="10"> {_esc(gp["unit"])}</font>'
                 if gp['unit'] else '')
    right = [
        Paragraph(_esc(gp['value_text']) + unit_html, val_st),
        Paragraph(('<u>' + _esc(gp['status_label']) + '</u>'
                   if gp['status'] != 'normal' else _esc(gp['status_label'])),
                  stat_st),
    ]

    inner = Table([[left, center, right]], colWidths=[lw, cw, rw])
    inner.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('LEFTPADDING', (0, 0), (0, 0), 0),
        ('RIGHTPADDING', (0, 0), (0, 0), 4),
        ('LEFTPADDING', (1, 0), (1, 0), 4),
        ('RIGHTPADDING', (1, 0), (1, 0), 4),
        ('LEFTPADDING', (2, 0), (2, 0), 4),
        ('RIGHTPADDING', (2, 0), (2, 0), 0),
        ('TOPPADDING', (0, 0), (-1, -1), 4),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
        ('LINEABOVE', (0, 0), (-1, 0), 0.8, _GRAY_LINE),
        ('LINEBELOW', (0, 0), (-1, 0), 0.8, _GRAY_LINE),
    ]))
    return inner
