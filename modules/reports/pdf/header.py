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


# ---- Icon fonts for contact-line glyphs (Segoe UI Symbol / Emoji) ----
_ICON_FONT = None
_EMOJI_FONT = None
_ICON_STATE = {'done': False}


def _icon_fonts():
    """Register Windows symbol fonts once; returns (icon_font, emoji_font)."""
    global _ICON_FONT, _EMOJI_FONT, _ICON_STATE
    if _ICON_STATE['done']:
        return _ICON_FONT, _EMOJI_FONT
    _ICON_STATE['done'] = True
    try:
        import os
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
        for font_name, path in (
            ('PdfIconFont', r'C:\Windows\Fonts\seguisym.ttf'),
            ('PdfEmojiFont', r'C:\Windows\Fonts\seguiemj.ttf'),
        ):
            if not os.path.exists(path):
                continue
            try:
                pdfmetrics.registerFont(TTFont(font_name, path))
                if font_name == 'PdfIconFont':
                    _ICON_FONT = font_name
                else:
                    _EMOJI_FONT = font_name
            except Exception:
                pass
    except Exception:
        pass
    return _ICON_FONT, _EMOJI_FONT


def _icon_seg(font, char, text):
    """One contact segment: icon glyph + text, or plain text as fallback."""
    if not text:
        return None
    if font:
        return f'<font face="{font}" size="9">{char}</font>&nbsp;&nbsp;{text}'
    return text


def _license_line(lab):
    """License line with a registration tick icon when the font is available."""
    txt = f"License #: {lab['license_no']}"
    icon_font, _ = _icon_fonts()
    if icon_font:
        return f'<font face="{icon_font}" size="8.5">✓</font>&nbsp;&nbsp;{txt}'
    return txt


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


def _fit_logo_to_height(logo, ref_height, max_h=34 * mm, max_w=80 * mm):
    """Grow the logo (never shrink) so its height matches ref_height, capped."""
    try:
        if not logo.drawHeight or not logo.drawWidth:
            return
        target_h = min(max(ref_height, logo.drawHeight), max_h)
        scale = min(target_h / logo.drawHeight, max_w / logo.drawWidth)
        if scale > 1.0:
            logo.drawHeight *= scale
            logo.drawWidth *= scale
    except Exception:
        pass


def _probe_height(rows, width):
    """Wrapped height of a list of table rows at the given width."""
    probe = Table(rows, colWidths=[width])
    probe.setStyle(TableStyle([
        ('BOTTOMPADDING', (0, 0), (-1, -1), 0),
        ('TOPPADDING', (0, 0), (-1, -1), 0),
    ]))
    try:
        _w, h = probe.wrap(width, 200 * mm)
        return h
    except Exception:
        return 30 * mm


def _header_table(width=None):
    """Return header flowable, layout driven by lab['header_style'].

    width: usable content width in points; defaults to 170mm so callers
    that don't know the frame width still get a sane layout.
    """
    lab = _get_lab()
    styles = getSampleStyleSheet()
    primary = _hex(lab['primary_color'])
    W = width if width else 170 * mm
    style_key = (lab.get('header_style') or 'centered').lower()
    if style_key == 'left':
        return _header_left(lab, styles, primary, W)
    if style_key == 'split':
        return _header_split(lab, styles, primary, W)
    if style_key == 'banner':
        return _header_banner(lab, styles, primary, W)
    return _header_centered(lab, styles, primary, W)



def _contact_line(lab):
    """Contact line: address on its own line; phone/email/website share line 2."""
    icon_font, emoji_font = _icon_fonts()
    addr = _icon_seg(icon_font, '⌖', (lab['address'] or '').replace('\n', ' '))
    rest = [p for p in (
        _icon_seg(icon_font, '☎', lab['phone']),
        _icon_seg(icon_font, '✉', lab['email']),
        _icon_seg(emoji_font, '🌐', lab['website']),
    ) if p]
    lines = ([addr] if addr else []) + (['&nbsp;&nbsp;&nbsp;&nbsp;'.join(rest)] if rest else [])
    return '<br/>'.join(lines)



def _header_banner(lab, styles, primary, W):
    """Logo only, full width. Use when the logo image already contains
    the lab name and tagline (like a banner)."""
    rows = []
    logo = _logo_flowable(lab, max_height_mm=30, max_width_mm=W / mm,
                         use_branding_size=False)
    if logo is None:
        # fall back to centered if no logo
        return _header_centered(lab, styles, primary, W)
    logo.hAlign = 'CENTER'
    # widen the drawn image to fill the page if possible
    iw, ih = logo.imageWidth, logo.imageHeight
    if iw and ih:
        target_w = W
        scale = min(target_w / iw, (30 * mm) / ih)
        logo.drawWidth = iw * scale
        logo.drawHeight = ih * scale
    rows.append([logo])
    t = Table(rows, colWidths=[W])
    t.setStyle(TableStyle([
        ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 0),
        ('TOPPADDING', (0, 0), (-1, -1), 0),
        ('LEFTPADDING', (0, 0), (-1, -1), 0),
        ('RIGHTPADDING', (0, 0), (-1, -1), 0),
    ]))
    return t


def _header_centered(lab, styles, primary, W):
    """Logo top, name + tagline + contact below, all centered."""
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
    text_rows = [[Paragraph(lab['name'], name_style)]]
    if lab['tagline']:
        text_rows.append([Paragraph(lab['tagline'], tag_style)])
    if lab.get('header_show_contact', True):
        cl = _contact_line(lab)
        if cl:
            text_rows.append([Paragraph(cl, contact_style)])
        if lab['license_no']:
            text_rows.append([Paragraph(_license_line(lab), license_style)])
    logo = _logo_flowable(lab, max_height_mm=22, max_width_mm=60)
    rows = []
    if logo is not None:
        _fit_logo_to_height(logo, _probe_height(text_rows, W),
                            max_h=34 * mm, max_w=min(90 * mm, W))
        rows.append([logo])
        rows.append([Spacer(1, 3 * mm)])
    rows.extend(text_rows)
    t = Table(rows, colWidths=[W])
    t.setStyle(TableStyle([
        ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 0),
        ('TOPPADDING', (0, 0), (-1, -1), 0),
        ('LEFTPADDING', (0, 0), (-1, -1), 0),
        ('RIGHTPADDING', (0, 0), (-1, -1), 0),
    ]))
    return t


def _header_side(lab, styles, primary, align=0, W=170 * mm):
    """Logo beside credentials; align=0 (left) or 2 (right/split).

    The logo column hugs the actual logo width, the logo height grows to
    match the credentials block, and the logo is vertically centered.
    """
    table_align = 'LEFT' if align == 0 else 'RIGHT'
    name_style = ParagraphStyle('LabName', parent=styles['Heading1'],
                                fontSize=18 if align == 0 else 16,
                                textColor=primary, alignment=align, spaceAfter=2)
    tag_style  = ParagraphStyle('Tagline', parent=styles['Normal'],
                                fontSize=9, textColor=colors.HexColor('#6c757d'),
                                alignment=align, spaceAfter=4 if align == 0 else 3)
    contact_style = ParagraphStyle('Contact', parent=styles['Normal'],
                                   fontSize=8, alignment=align,
                                   textColor=colors.HexColor('#495057'))

    right_rows = [[Paragraph(lab['name'], name_style)]]
    if lab['tagline']:
        right_rows.append([Paragraph(lab['tagline'], tag_style)])
    if lab.get('header_show_contact', True):
        cl = _contact_line(lab)
        if cl:
            right_rows.append([Paragraph(cl, contact_style)])
        if lab['license_no']:
            right_rows.append([Paragraph(_license_line(lab), contact_style)])

    rh = _probe_height(right_rows, max(W - 65 * mm, 40 * mm))
    logo = _logo_flowable(lab, max_height_mm=22, max_width_mm=55)
    if logo is not None:
        logo.hAlign = 'LEFT'
        _fit_logo_to_height(logo, rh, max_w=min(80 * mm, W - 45 * mm))
        left_w = min(getattr(logo, 'drawWidth', 55 * mm) + 3 * mm,
                     min(80 * mm, W - 45 * mm))
        right_w = W - left_w
        right = Table(right_rows, colWidths=[right_w])
        t = Table([[logo, right]], colWidths=[left_w, right_w])
        valign = 'MIDDLE'
    else:
        right = Table(right_rows, colWidths=[W])
        t = Table([[right]], colWidths=[W])
        valign = 'TOP'
    right.setStyle(TableStyle([
        ('ALIGN', (0, 0), (-1, -1), table_align),
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 0),
        ('TOPPADDING', (0, 0), (-1, -1), 0),
    ]))
    t.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), valign),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 0),
        ('TOPPADDING', (0, 0), (-1, -1), 0),
        ('LEFTPADDING', (0, 0), (-1, -1), 0),
        ('RIGHTPADDING', (0, 0), (-1, -1), 0),
    ]))
    return t


def _header_left(lab, styles, primary, W=170 * mm):
    """Logo left; name + tagline + contact + license beside it, left-aligned."""
    return _header_side(lab, styles, primary, align=0, W=W)


def _header_split(lab, styles, primary, W=170 * mm):
    """Two-column header — logo left, name + contact right-aligned."""
    return _header_side(lab, styles, primary, align=2, W=W)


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
    canvas.setFillColor(primary)
    canvas.drawCentredString(page_w / 2, y - 5 * mm, lab.get('name', 'LABORATORY'))

    # Tagline
    canvas.setFont('Helvetica', 8)
    canvas.setFillColor(colors.HexColor('#6c757d'))
    if lab.get('tagline'):
        canvas.drawCentredString(page_w / 2, y - 9 * mm, lab['tagline'])

    # Contact line — icon + text segments, centered as one row
    icon_font, emoji_font = _icon_fonts()
    _segs = []
    for _f, _ch, _txt in (
        (icon_font, '⌖', lab.get('address', '').split('\n')[0] if lab.get('address') else ''),
        (icon_font, '☎', lab.get('phone', '')),
        (icon_font, '✉', lab.get('email', '')),
        (emoji_font, '🌐', lab.get('website', '')),
    ):
        if _txt:
            _segs.append((_f, _ch, _txt))
    contact_y = y - 13 * mm
    if _segs and icon_font:
        pieces = []
        for _f, _ch, _txt in _segs:
            if _f:
                pieces.append((_f, _ch + '  ', 7.5))
            pieces.append(('Helvetica', _txt + '    ', 7.5))
        total = sum(canvas.stringWidth(t, fn, fs) for fn, t, fs in pieces)
        x = page_w / 2 - total / 2
        canvas.setFillColor(colors.HexColor('#6c757d'))
        for fn, t, fs in pieces:
            canvas.setFont(fn, fs)
            canvas.drawString(x, contact_y, t)
            x += canvas.stringWidth(t, fn, fs)
    else:
        contact = ' · '.join(t for _f, _ch, t in _segs)
        if contact:
            canvas.setFont('Helvetica', 7.5)
            canvas.setFillColor(colors.HexColor('#6c757d'))
            canvas.drawCentredString(page_w / 2, contact_y, contact)

    # Divider - colour and visibility come from the Branding page
    if lab.get('header_show_divider', True):
        canvas.setStrokeColor(_divider_color(lab, primary))
        canvas.setLineWidth(1.5)
        canvas.line(left, y - 16 * mm, page_w - right, y - 16 * mm)

    canvas.restoreState()


# ============================================================
# Continuation-page header (thin strip) — drawn by onLaterPages
# ============================================================
def draw_continuation_header(canvas, doc, order=None, show_header=True,
                             content_top_pt=None):
    """Full branded header + patient box, aligned to the frame content top.

    content_top_pt: y-coordinate (points, bottom-left origin) of the top of
    the text frame. When given, the whole letterhead+patient-box block is
    bottom-anchored a few points above it — the reserved top strip is sized
    for the tallest patient box, so top-anchoring would leave dead space
    between the box and the report body on shorter boxes.
    """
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
    cursor_top = page_h - 4 * mm   # small outer top padding
    cursor = cursor_top

    # Bottom-anchor the block when the caller tells us where content starts.
    if content_top_pt is not None:
        try:
            _hh = (_header_table(content_w).wrap(content_w, page_h)[1]
                   if show_header else 0.0)
        except Exception:
            _hh = 12 * mm if show_header else 0.0
        try:
            from .patient_box import _patient_info_table as _pbit
            _ph = (_pbit(order, content_w).wrap(content_w, page_h)[1]
                   if order is not None else 0.0)
        except Exception:
            _ph = 20 * mm if order is not None else 0.0
        _block_h = _hh + (2 * mm if show_header else 0.0) + _ph
        _anchored_top = content_top_pt + 3.0 + _block_h  # 3pt gap above frame
        if _anchored_top <= cursor_top:
            cursor = _anchored_top

    canvas.saveState()

    # --- Header table ---
    if show_header:
        try:
            hdr = _header_table(content_w)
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
            from .patient_box import _patient_info_table
            pbox = _patient_info_table(order, content_w)
            pw, ph = pbox.wrap(content_w, page_h)
            pbox.drawOn(canvas, left, cursor - ph)
            cursor -= ph
        except Exception as e:
            import traceback; traceback.print_exc(); print(f'[cont-header] patient box failed: {e}')

    canvas.restoreState()
