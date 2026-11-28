"""Patient + order info box — 5-column layout with QR top-right."""
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, Table, TableStyle, Image

from .base import _fmt_dt_pretty
from .branding import _get_lab, _hex
from .qr import qr_png_bytes


def _patient_info_table(order, width=None):
    """4-column patient + order info with QR code on the right.

    width: optional target width (points). Column widths are scaled to fill it
    so the box aligns with the header divider and results table.
    """
    lab = _get_lab()

    styles = getSampleStyleSheet()
    # Metrics mirror the shared HTML patient box (_report_chrome.html):
    # 10px bold labels (~7.5pt) / 11px values (~8.25pt).
    label_style = ParagraphStyle('PB_Lbl', parent=styles['Normal'],
                                 fontSize=9, leading=10.5,
                                 fontName='Helvetica-Bold',
                                 textColor=colors.black,
                                 alignment=1)
    value_style = ParagraphStyle('PB_Val', parent=styles['Normal'],
                                 fontSize=8.25, leading=9.75,
                                 textColor=colors.black,
                                 alignment=1)

    def block(label, value):
        return [
            Paragraph(label, label_style),
            Paragraph(str(value if value not in (None, '') else '-'), value_style),
        ]

    registered_pretty = _fmt_dt_pretty(order.created_at) or '-'
    from modules.orders.models import OrderStatus
    status_label = OrderStatus.LABELS.get(order.status, order.status.capitalize())

    patient_code = getattr(order.patient, 'patient_code', None) or '-'
    mrn = getattr(order.patient, 'mrn', None) or '-'
    mobile = order.patient_display_phone or '-'
    age_str = order.patient_display_age or '-'
    gender = order.patient_display_gender or '-'
    age_gender = f'{age_str} / {gender}'

    doctor_name = order.referred_by_name or (
        order.doctor.full_name if order.doctor else '-')

    ref_value = order.company_name or 'Walk-in'

    # 5 data columns + QR: MR/Mobile | Name/Age-Gender | RegAt/RegOn |
    # Reference/Consultant | Case-No/Patient-No
    col1_r1 = block('MR #:', mrn)
    col1_r2 = block('Mobile #:', mobile)

    col2_r1 = block('Patient Name:', order.patient_display_name)
    col2_r2 = block('Age/Gender:', age_gender)

    col3_r1 = block('Registered At:', lab.get('name') or '-')
    col3_r2 = block('Registered On:', registered_pretty)

    col4_r1 = block('Reference:', ref_value)
    col4_r2 = block('Consultant:', doctor_name)

    col5_r1 = block('Case # / Lab #:', order.order_code)
    col5_r2 = block('Patient #:', patient_code)

    rows = [
        [col1_r1[0], col2_r1[0], col3_r1[0], col4_r1[0], col5_r1[0]],
        [col1_r1[1], col2_r1[1], col3_r1[1], col4_r1[1], col5_r1[1]],
        [col1_r2[0], col2_r2[0], col3_r2[0], col4_r2[0], col5_r2[0]],
        [col1_r2[1], col2_r2[1], col3_r2[1], col4_r2[1], col5_r2[1]],
    ]

    # ---- QR (blank until content decided) ----
    qr_flowable = None
    try:
        from core.models import LabSettings
        s = LabSettings.get()
        show_qr = bool(getattr(s, 'report_show_qr', True)) if s else True
    except Exception:
        show_qr = True

    if show_qr:
        buf = qr_png_bytes(order.order_code or '')
        if buf:
            qr_flowable = Image(buf, width=22 * mm, height=22 * mm)
            qr_flowable.hAlign = 'CENTER'

    if qr_flowable is not None:
        for i, r in enumerate(rows):
            r.append(qr_flowable if i == 0 else '')

    n_cols = len(rows[0])
    # Equal-width data columns + fixed QR slot — same fractions as the
    # HTML box (5 × 17% + ~15% QR).
    if qr_flowable is not None:
        _prop = [34, 34, 34, 34, 34, 30]
    else:
        _prop = [34, 34, 34, 34, 34]
    _total = float(sum(_prop))
    if width:
        col_widths = [w / _total * width for w in _prop]
    else:
        col_widths = [w * mm for w in _prop]

    t = Table(rows, colWidths=col_widths)

    style = [
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('LEFTPADDING', (0, 0), (-1, -1), 3),
        ('RIGHTPADDING', (0, 0), (-1, -1), 3),
        ('TOPPADDING', (0, 0), (-1, -1), 1),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 1),
        ('BOX', (0, 0), (-1, -1), 0.75, colors.HexColor('#adb5bd')),
        ('ROUNDEDCORNERS', [7.5, 7.5, 7.5, 7.5]),
        # Alternating row shading — label rows light gray, value rows white
        ('BACKGROUND', (0, 0), (4, 0), colors.HexColor('#f1f3f5')),
        ('BACKGROUND', (0, 2), (4, 2), colors.HexColor('#f1f3f5')),
    ]
    if qr_flowable is not None:
        style.append(('BACKGROUND', (5, 0), (5, 3), colors.white))
        style.append(('SPAN', (5, 0), (5, 3)))
        style.append(('VALIGN', (5, 0), (5, 3), 'MIDDLE'))
        style.append(('ALIGN', (5, 0), (5, 3), 'CENTER'))

    t.setStyle(TableStyle(style))
    return t
