"""Report header — lab name, logo, contact info."""
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, Spacer, Table, TableStyle, Image

from .branding import _get_lab, _hex


# Logo max height / width in mm for each Branding-page header_logo_size.
_LOGO_SIZES = {
    'small':  (14, 38),
    'medium': (22, 60),
    'large':  (30, 88),
}


def _divider_color(lab, primary):
    """Divider colour: Branding header_divider_color, else primary colour."""
    raw = (lab.get('header_divider_color') or '').strip()
    if not raw:
        return primary
    try:
        return colors.HexColor(raw)
    except Exception:
        return primary


def _logo_flowable(lab, max_height_mm=22, max_width_mm=60, use_branding_size=True):
    """Return an Image flowable for the logo, or None.

    Honours the Branding page's header_logo_size (small / medium / large).
    Callers that need a fixed size (the banner layout) pass
    use_branding_size=False.
    """
    if use_branding_size:
        override = _LOGO_SIZES.get((lab.get('header_logo_size') or '').lower())
        if override:
            max_height_mm, max_width_mm = override
    if not lab.get('logo_path'):
        return None
    try:
        img = Image(lab['logo_path'])
        iw, ih = img.imageWidth, img.imageHeight
        if not iw or not ih:
            return None
        max_h = max_height_mm * mm
        max_w = max_width_mm * mm
        scale = min(max_w / iw, max_h / ih, 1.0)
        img.drawWidth = iw * scale
        img.drawHeight = ih * scale
        img.hAlign = 'CENTER'
        return img
    except Exception:
        return None


def _header_table():
    """Return header flowable, layout driven by lab['header_style']."""
    lab = _get_lab()
    styles = getSampleStyleSheet()
    primary = _hex(lab['primary_color'])
    style_key = (lab.get('header_style') or 'centered').lower()
    if style_key == 'left':
        return _header_left(lab, styles, primary)
    if style_key == 'split':
        return _header_split(lab, styles, primary)
    if style_key == 'banner':
        return _header_banner(lab, styles, primary)
    return _header_centered(lab, styles, primary)



def _contact_line(lab):
    parts = [p for p in [lab['address'], lab['phone'], lab['email'], lab['website']] if p]
    return ' ? '.join(parts) if parts else ''



def _header_banner(lab, styles, primary):
    """Logo only, full width. Use when the logo image already contains
    the lab name and tagline (like a banner)."""
    rows = []
    logo = _logo_flowable(lab, max_height_mm=30, max_width_mm=170,
                         use_branding_size=False)
    if logo is None:
        # fall back to centered if no logo
        return _header_centered(lab, styles, primary)
    logo.hAlign = 'CENTER'
    # widen the drawn image to fill the page if possible
    iw, ih = logo.imageWidth, logo.imageHeight
    if iw and ih:
        target_w = 170 * mm
        scale = min(target_w / iw, (30 * mm) / ih)
        logo.drawWidth = iw * scale
        logo.drawHeight = ih * scale
    rows.append([logo])
    t = Table(rows, colWidths=[170 * mm])
    t.setStyle(TableStyle([
        ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 0),
        ('TOPPADDING', (0, 0), (-1, -1), 0),
        ('LEFTPADDING', (0, 0), (-1, -1), 0),
        ('RIGHTPADDING', (0, 0), (-1, -1), 0),
    ]))
    return t


def _header_centered(lab, styles, primary):
    """Current default ? logo top, name + tagline + contact below, all centered."""
    name_style = ParagraphStyle('LabName', parent=styles['Heading1'],
                                fontSize=18, textColor=primary, alignment=1, spaceAfter=2)
    tag_style  = ParagraphStyle('Tagline', parent=styles['Normal'],
                                fontSize=9, textColor=colors.HexColor('#6c757d'),
                                alignment=1, spaceAfter=4)
    contact_style = ParagraphStyle('Contact', parent=styles['Normal'],
                                   fontSize=8, alignment=1,
                                   textColor=colors.HexColor('#495057'))
    license_style = ParagraphStyle('License', parent=styles['Normal'],
                                   fontSize=7.5, alignment=1,
                                   textColor=colors.HexColor('#6c757d'))
    rows = []
    logo = _logo_flowable(lab, max_height_mm=22, max_width_mm=60)
    if logo is not None:
        rows.append([logo])
        rows.append([Spacer(1, 3 * mm)])
    rows.append([Paragraph(lab['name'], name_style)])
    if lab['tagline']:
        rows.append([Paragraph(lab['tagline'], tag_style)])
    if lab.get('header_show_contact', True):
        cl = _contact_line(lab)
        if cl:
            rows.append([Paragraph(cl, contact_style)])
        if lab['license_no']:
            rows.append([Paragraph(f"License #: {lab['license_no']}", license_style)])
    t = Table(rows, colWidths=[170 * mm])
    t.setStyle(TableStyle([
        ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 0),
        ('TOPPADDING', (0, 0), (-1, -1), 0),
        ('LEFTPADDING', (0, 0), (-1, -1), 0),
        ('RIGHTPADDING', (0, 0), (-1, -1), 0),
    ]))
    return t


def _header_left(lab, styles, primary):
    """Logo top-left, name + tagline + contact stacked left-aligned."""
    name_style = ParagraphStyle('LabName', parent=styles['Heading1'],
                                fontSize=18, textColor=primary, alignment=0, spaceAfter=2)
    tag_style  = ParagraphStyle('Tagline', parent=styles['Normal'],
                                fontSize=9, textColor=colors.HexColor('#6c757d'),
                                alignment=0, spaceAfter=4)
    contact_style = ParagraphStyle('Contact', parent=styles['Normal'],
                                   fontSize=8, alignment=0,
                                   textColor=colors.HexColor('#495057'))
    rows = []
    logo = _logo_flowable(lab, max_height_mm=22, max_width_mm=60)
    if logo is not None:
        logo.hAlign = 'LEFT'
        rows.append([logo])
        rows.append([Spacer(1, 2 * mm)])
    rows.append([Paragraph(lab['name'], name_style)])
    if lab['tagline']:
        rows.append([Paragraph(lab['tagline'], tag_style)])
    if lab.get('header_show_contact', True):
        cl = _contact_line(lab)
        if cl:
            rows.append([Paragraph(cl, contact_style)])
        if lab['license_no']:
            rows.append([Paragraph(f"License #: {lab['license_no']}", contact_style)])
    t = Table(rows, colWidths=[170 * mm])
    t.setStyle(TableStyle([
        ('ALIGN', (0, 0), (-1, -1), 'LEFT'),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 0),
        ('TOPPADDING', (0, 0), (-1, -1), 0),
        ('LEFTPADDING', (0, 0), (-1, -1), 0),
        ('RIGHTPADDING', (0, 0), (-1, -1), 0),
    ]))
    return t


def _header_split(lab, styles, primary):
    """Two-column header ? logo left, name + contact right."""
    name_style = ParagraphStyle('LabName', parent=styles['Heading1'],
                                fontSize=16, textColor=primary, alignment=2, spaceAfter=2)
    tag_style  = ParagraphStyle('Tagline', parent=styles['Normal'],
                                fontSize=9, textColor=colors.HexColor('#6c757d'),
                                alignment=2, spaceAfter=3)
    contact_style = ParagraphStyle('Contact', parent=styles['Normal'],
                                   fontSize=8, alignment=2,
                                   textColor=colors.HexColor('#495057'))

    right_rows = [[Paragraph(lab['name'], name_style)]]
    if lab['tagline']:
        right_rows.append([Paragraph(lab['tagline'], tag_style)])
    if lab.get('header_show_contact', True):
        cl = _contact_line(lab)
        if cl:
            right_rows.append([Paragraph(cl, contact_style)])
        if lab['license_no']:
            right_rows.append([Paragraph(f"License #: {lab['license_no']}", contact_style)])

    right = Table(right_rows, colWidths=[100 * mm])
    right.setStyle(TableStyle([
        ('ALIGN', (0, 0), (-1, -1), 'RIGHT'),
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 0),
        ('TOPPADDING', (0, 0), (-1, -1), 0),
    ]))

    logo = _logo_flowable(lab, max_height_mm=22, max_width_mm=55)
    if logo is not None:
        logo.hAlign = 'LEFT'
        left_cell = logo
    else:
        left_cell = Paragraph('', styles['Normal'])

    t = Table([[left_cell, right]], colWidths=[65 * mm, 105 * mm])
    t.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 0),
        ('TOPPADDING', (0, 0), (-1, -1), 0),
        ('LEFTPADDING', (0, 0), (-1, -1), 0),
        ('RIGHTPADDING', (0, 0), (-1, -1), 0),
    ]))
    return t


# ============================================================
# Canvas-drawable header — for onLaterPages repeat
# ============================================================
def draw_letterhead_on_canvas(canvas, doc):
    """Draw the letterhead (logo + lab name + contact + divider) at the
    top of the current page. Called from doc.build's onLaterPages."""
    from reportlab.lib.units import mm
    from reportlab.lib import colors
    from .branding import _get_lab

    lab = _get_lab()
    page_w, page_h = doc.pagesize
    left = doc.leftMargin
    right = doc.rightMargin
    top = 15 * mm

    try:
        primary = colors.HexColor(lab.get('primary_color') or '#0d6efd')
    except Exception:
        primary = colors.HexColor('#0d6efd')

    canvas.saveState()

    y = page_h - top
    # Lab name (centered)
    canvas.setFont('Helvetica-Bold', 16)
    canvas.setFillColor(colors.HexColor('#b91c1c'))  # red-ish
    canvas.drawCentredString(page_w / 2, y - 5 * mm, lab.get('name', 'LABORATORY'))

    # Tagline
    canvas.setFont('Helvetica', 8)
    canvas.setFillColor(colors.HexColor('#6c757d'))
    if lab.get('tagline'):
        canvas.drawCentredString(page_w / 2, y - 9 * mm, lab['tagline'])

    # Contact line
    contact = ' · '.join(filter(None, [
        lab.get('address', '').split('\n')[0] if lab.get('address') else '',
        lab.get('phone', ''),
        lab.get('email', ''),
    ]))
    if contact:
        canvas.setFont('Helvetica', 7.5)
        canvas.drawCentredString(page_w / 2, y - 13 * mm, contact)

    # Divider - colour and visibility come from the Branding page
    if lab.get('header_show_divider', True):
        canvas.setStrokeColor(_divider_color(lab, primary))
        canvas.setLineWidth(1.5)
        canvas.line(left, y - 16 * mm, page_w - right, y - 16 * mm)

    canvas.restoreState()


# ============================================================
# Continuation-page header (thin strip) — drawn by onLaterPages
# ============================================================
def draw_continuation_header(canvas, doc, order=None):
    """Full branded header + patient box on pages 2+, aligned to TOP_LATER."""
    from reportlab.lib.units import mm
    from reportlab.lib import colors
    from .branding import _get_lab

    lab = _get_lab()
    page_w, page_h = doc.pagesize
    left = doc.leftMargin
    right = doc.rightMargin
    content_w = page_w - left - right

    try:
        primary = colors.HexColor(lab.get('primary_color') or '#0d6efd')
    except Exception:
        primary = colors.HexColor('#0d6efd')

    # 48mm reserved frame-top on continuation pages
    TOP_LATER_pt = 48 * mm
    # Top of usable content area:
    content_top = page_h - TOP_LATER_pt
    # Cursor starts just above content_top; we build DOWNWARD visually upward.
    cursor = page_h - 4 * mm   # small outer top padding

    canvas.saveState()

    # --- Header table ---
    try:
        hdr = _header_table()
        hw, hh = hdr.wrap(content_w, page_h)
        hdr.drawOn(canvas, left, cursor - hh)
        cursor -= hh
    except Exception as e:
        print(f'[cont-header] header failed: {e}')
        canvas.setFont('Helvetica-Bold', 10)
        canvas.setFillColor(primary)
        canvas.drawString(left, cursor - 8*mm, lab.get('name', 'LABORATORY'))
        cursor -= 12 * mm

    cursor -= 1 * mm

    # --- Divider - colour and visibility come from the Branding page ---
    if lab.get('header_show_divider', True):
        canvas.setStrokeColor(_divider_color(lab, primary))
        canvas.setLineWidth(1.2)
        canvas.line(left, cursor, page_w - right, cursor)
    cursor -= 1 * mm

    # --- Patient box ---
    if order is not None:
        try:
            pbox = _patient_info_table(order)
            pw, ph = pbox.wrap(content_w, page_h)
            pbox.drawOn(canvas, left, cursor - ph)
            cursor -= ph
        except Exception as e:
            import traceback; traceback.print_exc(); print(f'[cont-header] patient box failed: {e}')

    canvas.restoreState()
