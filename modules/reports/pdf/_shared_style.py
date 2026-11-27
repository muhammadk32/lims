"""Single source of truth for report block styling.

Every department's report block MUST import from here so that all
reports (chemistry, hematology, urinalysis, culture, molecular) share
the same outer border, inner grid, and corner radius.
"""

from reportlab.lib import colors


# --- Universal border palette ---
OUTER_BORDER_COLOR = colors.black
OUTER_BORDER_WIDTH = 1.2
INNER_GRID_COLOR = colors.HexColor('#adb5bd')
INNER_GRID_WIDTH = 0.5
CORNER_RADIUS = 8


def apply_block_style(table, extra_cmds=None, rounded=True,
                      outer_color=None, outer_width=None):
    """Apply the standard ADAM Labs block look to a ReportLab Table.

    - Rounded outer BOX (black, 1.2pt by default; override with
      outer_color / outer_width for softer borders)
    - Grey inner GRID (0.5pt)
    - Standard cell padding
    - Any extra commands from `extra_cmds` are appended (e.g. BACKGROUND, SPAN)

    Usage:
        t = Table(data)
        apply_block_style(t)
    """
    from reportlab.platypus import TableStyle

    _oc = outer_color if outer_color is not None else OUTER_BORDER_COLOR
    _ow = OUTER_BORDER_WIDTH if outer_width is None else outer_width
    cmds = [
        ('GRID', (0, 0), (-1, -1), INNER_GRID_WIDTH, INNER_GRID_COLOR),
        ('BOX', (0, 0), (-1, -1), _ow, _oc),
    ]
    if rounded:
        cmds.append(('ROUNDEDCORNERS', [CORNER_RADIUS]*4))

    cmds.extend([
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('LEFTPADDING', (0, 0), (-1, -1), 5),
        ('RIGHTPADDING', (0, 0), (-1, -1), 5),
        ('TOPPADDING', (0, 0), (-1, -1), 3),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 3),
    ])

    if extra_cmds:
        cmds.extend(extra_cmds)

    table.setStyle(TableStyle(cmds))
    return table


def resolve_section_titles(test, default_label=''):
    """Return list of title strings to render for a test's section banner.

    Modes:
      A -> [report_name]              (report name replaces default)
      B -> [category REPORT]           (category only)
      C -> [report_name, category REPORT]  (both, deduped)
      D -> []                          (nothing)
    Falls back to default_label if test/category not usable.
    """
    if test is None:
        return [default_label] if default_label else []

    rn = (getattr(test, 'report_name', '') or '').strip().upper()
    mode = (getattr(test, 'report_name_mode', 'C') or 'C').upper()

    cat = ''
    cr = getattr(test, 'category_ref', None)
    if cr:
        cat = ((getattr(cr, 'name', '') or '').strip()).upper()
    cat_label = (cat + ' REPORT') if cat else ''

    if mode == 'D':
        return []
    if mode == 'A':
        return [rn] if rn else ([default_label] if default_label else [])
    if mode == 'B':
        return [cat_label] if cat_label else ([default_label] if default_label else [])
    if mode == 'C':
        out = []
        if rn:
            out.append(rn)
        if cat_label and cat_label != rn and cat_label not in out:
            out.append(cat_label)
        if not out and default_label:
            out.append(default_label)
        # dedupe preserving order
        seen = set()
        out = [x for x in out if not (x in seen or seen.add(x))]
        return out
    return [cat_label or default_label] if (cat_label or default_label) else []


def centered_title_col_widths(title_html, width,
                              font_name='Helvetica-Bold', font_size=12):
    """Return [left, mid, right] colWidths so `title_html` sits dead-centre
    across `width`, leaving equal space on both sides. The right column still
    reaches the far edge for right-aligned dates."""
    import re
    from reportlab.pdfbase.pdfmetrics import stringWidth
    tw = 0.0
    for ln in re.split(r'<br\s*/?>', title_html or ''):
        plain = re.sub(r'<[^>]+>', '', ln).strip()
        if plain:
            tw = max(tw, stringWidth(plain, font_name, font_size))
    tw = min(max(tw * 1.04, 8.0), width * 0.70)
    side = max((width - tw) / 2.0, 4.0)
    return [side, width - 2 * side, side]
