"""Histopathology / cytology narrative report block."""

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
