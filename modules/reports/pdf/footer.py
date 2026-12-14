"""Bottom-of-page footer stack + abnormal-results note."""
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, Spacer

from .base import _now, _fmt_dt
from .branding import _get_lab

BOTTOM_PANEL_HEIGHT = 80  # footer measured max y=72.7pt + 8pt buffer

PROV_COLOR = colors.HexColor('#800000')
PROV_LABEL = 'Provision:'
PROV_TEXT = (
    'This report has been prepared with the utmost care and professional '
    'expertise; however, no legal responsibility or financial liability is '
    'accepted for any unavoidable errors and omissions. Due to the lack of '
    'identity verification of the person, this report is not valid for '
    'claims, compensations, or presentation in a court of law.'
)


def _wrap_lines(canvas, text, font_name, font_size, max_width):
    """Greedy word-wrap `text` to `max_width` points using the given font."""
    lines, cur = [], ''
    for word in text.split():
        trial = (cur + ' ' + word).strip()
        if cur and canvas.stringWidth(trial, font_name, font_size) > max_width:
            lines.append(cur)
            cur = word
        else:
            cur = trial
    if cur:
        lines.append(cur)
    return lines


def _draw_justified(canvas, line, x, y, font_name, font_size, max_width):
    """Draw `line` left-aligned at x, stretching inter-word spaces so the
    line's right edge lands at x + max_width (last line stays left-aligned)."""
    words = line.split(' ')
    if len(words) < 2:
        canvas.drawString(x, y, line)
        return
    space_w = canvas.stringWidth(' ', font_name, font_size)
    total = canvas.stringWidth(line, font_name, font_size)
    extra = (max_width - total) / (len(words) - 1)
    if extra <= 0:
        canvas.drawString(x, y, line)
        return
    cx = x
    for i, word in enumerate(words):
        canvas.drawString(cx, y, word)
        if i < len(words) - 1:
            cx += canvas.stringWidth(word, font_name, font_size) + space_w + extra


def _get_active_signatures(dept_ids=None):
    """Active ReportSignature rows, or [] if unavailable."""
    try:
        from core.models import ReportSignature
        return ReportSignature.for_departments(dept_ids)
    except Exception as e:
        print(f'[pdf.footer] _get_active_signatures failed: {e}')
        return []


def _get_printer_name():
    """Login (username) of the user printing this report, or 'Guest'."""
    try:
        from flask_login import current_user
        if current_user and getattr(current_user, 'is_authenticated', False):
            return (getattr(current_user, 'username', None)
                    or getattr(current_user, 'full_name', None)
                    or 'Guest')
    except Exception:
        pass
    return 'Guest'


def _draw_page_bottom(canvas, doc, dept_ids=None):
    """Referral-style footer — pixel-accurate from measured referral PDF."""
    sigs = _get_active_signatures(dept_ids)
    lab = _get_lab()

    canvas.saveState()

    page_width, page_height = getattr(doc, 'pagesize', None) or A4

    # --- Column X positions (measured from referral PDF) ---
    # Spread signature columns evenly across the A4 page width
    PAGE_LEFT = 8.7
    PAGE_RIGHT = page_width - 8.7
    n_sigs = len(sigs) if sigs else 0
    if n_sigs > 0:
        gap = (PAGE_RIGHT - PAGE_LEFT) / n_sigs
        COL_X = [PAGE_LEFT + i * gap for i in range(n_sigs)]
    else:
        COL_X = []
    RIGHT_EDGE_X = page_width - 8.7
    DATE_X = RIGHT_EDGE_X - 72  # 1 inch left of right edge for date

    # Column width (for centering sigs within their column)
    COL_W = (PAGE_RIGHT - PAGE_LEFT) / max(n_sigs, 1) if n_sigs > 0 else 0

    # --- Font sizes (measured) ---
    SZ_SIG_NAME = 7.5
    SZ_SIG_QUALS = 7.1
    SZ_SIG_DESIG = 7.1
    SZ_BOTTOM = 8.9

    # --- Y positions (from page bottom, measured) ---
    Y_SIG_NAME = 44.6
    Y_SIG_QUALS = 31.2
    Y_SIG_DESIG = 20.7
    Y_BOTTOM_ROW = 5.9

    # --- 1. Provision paragraph: inline bold-underlined label, justified ---
    prov_left = 10.2
    prov_right = page_width - 10.2
    avail_full = prov_right - prov_left
    # Gray separator sits between the provision text and signature names.
    # Signature-name glyph tops are ~y=50, so the line goes at y=52 and the
    # last body-line baseline is raised to prov_bottom to clear it.
    LINE_Y = 52.0
    prov_bottom = 56.0

    prov_size = 8.5
    lines = []
    label_w = 0.0
    for _sz in (8.5, 8.0, 7.5, 7.0):
        canvas.setFont('Helvetica', _sz)
        lw = canvas.stringWidth(PROV_LABEL, 'Helvetica-Bold', _sz)
        space_w = canvas.stringWidth(' ', 'Helvetica', _sz)
        avail_first = avail_full - lw - space_w
        # Greedy wrap; the first line loses `label + space` of width
        ls, cur = [], ''
        for word in PROV_TEXT.split():
            limit = avail_first if not ls else avail_full
            trial = (cur + ' ' + word).strip()
            if cur and canvas.stringWidth(trial, 'Helvetica', _sz) > limit:
                ls.append(cur)
                cur = word
            else:
                cur = trial
        if cur:
            ls.append(cur)
        leading = _sz + 1.0
        top_glyph = prov_bottom + (len(ls) - 1) * leading + 0.75 * _sz
        if len(ls) <= 3 and top_glyph <= 80.5:
            prov_size, lines, label_w = _sz, ls, lw
            break
    else:
        prov_size, label_w = _sz, lw

    leading = prov_size + 1.0
    prov_top = prov_bottom + (len(lines) - 1) * leading

    canvas.setFillColor(PROV_COLOR)
    canvas.setFont('Helvetica-Bold', prov_size)
    canvas.drawString(prov_left, prov_top, PROV_LABEL)
    canvas.setStrokeColor(PROV_COLOR)
    canvas.setLineWidth(0.5)
    canvas.line(prov_left, prov_top - 2.3, prov_left + label_w, prov_top - 2.3)

    canvas.setFont('Helvetica', prov_size)
    first_offset = label_w + canvas.stringWidth(' ', 'Helvetica', prov_size)
    for i, line in enumerate(lines):
        y = prov_bottom + (len(lines) - 1 - i) * leading
        offset = first_offset if i == 0 else 0.0
        if i == len(lines) - 1:
            canvas.drawString(prov_left + offset, y, line)
        else:
            _draw_justified(
                canvas, line, prov_left + offset, y,
                'Helvetica', prov_size, avail_full - offset,
            )

    # --- 2. Gray separator line ---
    canvas.setStrokeColor(colors.HexColor('#D1D5DB'))
    canvas.setLineWidth(0.8)
    canvas.line(prov_left, LINE_Y, prov_right, LINE_Y)

    # --- 3. Signature grid (4 cols × N rows) ---
    if sigs:
        for i, sig in enumerate(sigs):
            col = i % 4
            row = i // 4
            x = COL_X[col]
            row_offset = row * 35.0  # ~35pt between rows

            # Column center X for this sig
            col_center = x + COL_W / 2

            # Name (centered in column)
            canvas.setFont('Helvetica-Bold', SZ_SIG_NAME)
            canvas.setFillColor(colors.HexColor('#000000'))
            canvas.drawCentredString(col_center, Y_SIG_NAME - row_offset, sig.name or '-')

            # Qualifications (centered)
            if sig.qualifications:
                canvas.setFont('Helvetica', SZ_SIG_QUALS)
                canvas.setFillColor(colors.HexColor('#000000'))
                canvas.drawCentredString(
                    col_center, Y_SIG_QUALS - row_offset,
                    (sig.qualifications or '').replace('\n', ', ')[:80]
                )

            # Designation (centered)
            if sig.designation:
                canvas.setFont('Helvetica', SZ_SIG_DESIG)
                canvas.setFillColor(colors.HexColor('#000000'))
                canvas.drawCentredString(col_center, Y_SIG_DESIG - row_offset, sig.designation)

    # --- 4. Bottom row: printed-by user | Page N of M | date | time ---
    from datetime import datetime
    now = datetime.now()
    date_str = now.strftime('%m/%d/%Y')
    hour = now.hour % 12 or 12
    ampm = 'AM' if now.hour < 12 else 'PM'
    time_str = f'{hour}:{now.minute:02d}:{now.second:02d}{ampm}'

    try:
        page_num = canvas.getPageNumber()
    except Exception:
        page_num = 1
    total_pages = getattr(canvas, '_total_pages', page_num)

    canvas.setFont('Helvetica', SZ_BOTTOM)
    canvas.setFillColor(colors.HexColor('#000000'))
    canvas.drawString(10.2, Y_BOTTOM_ROW, _get_printer_name())
    canvas.drawCentredString(page_width / 2 - 15, Y_BOTTOM_ROW, f'Page {page_num} of {total_pages}')
    canvas.drawRightString(DATE_X, Y_BOTTOM_ROW, date_str)
    canvas.drawRightString(RIGHT_EDGE_X, Y_BOTTOM_ROW, time_str)

    canvas.restoreState()

def _footer_flowables(abnormal_count):
    """The abnormal-results note (flows right after the table)."""
    styles = getSampleStyleSheet()
    small = ParagraphStyle(
        'Small', parent=styles['Normal'], fontSize=8,
        textColor=colors.HexColor('#6c757d'),
    )

    elements = []
    elements.append(Spacer(1, 6 * mm))

        # abnormal-note flag removed
    # Normal-range positive flag removed — it was misleading on PCR/qualitative reports.

    return elements
