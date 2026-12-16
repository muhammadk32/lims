"""Graphical (clinical-chemistry style) result block.

Shared by the HTML report template (SVG) and the ReportLab PDF builder
(canvas flowable). Enabled per-test via Test.show_result_graph.
"""
import math
import re
from html import unescape as _unescape
from xml.sax.saxutils import escape as _xesc

from markupsafe import Markup

from modules.tests.ranges import range_meta_for_order

# Result callout color — monochrome report styling (black for all statuses)
STATUS_COLORS = {
    'high':   '#000000',
    'normal': '#000000',
    'low':    '#000000',
}
STATUS_LABELS = {
    'high':   'High',
    'normal': 'Normal',
    'low':    'Low',
}
# Soft tints for the low/normal/high zones on the chart
ZONE_COLORS = {
    'low':    '#FCA5A5',
    'normal': '#86EFAC',
    'high':   '#FCA5A5',
}

_NUM_RE = re.compile(r'-?\d+(?:\.\d+)?')


def result_number(value):
    """First numeric value found in a result string, or None."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    m = _NUM_RE.search(str(value))
    if not m:
        return None
    try:
        return float(m.group(0))
    except ValueError:
        return None


def _fmt(v):
    """Compact number formatting for axis labels / legend."""
    if v is None:
        return ''
    if abs(v - round(v)) < 1e-9:
        return str(int(round(v)))
    s = f'{v:.4f}'.rstrip('0').rstrip('.')
    return s


def _nice_step(raw):
    """Round `raw` up to a 1/2/2.5/5 x 10^n step."""
    if raw <= 0:
        return 1.0
    exp = math.floor(math.log10(raw))
    base = 10 ** exp
    for m in (1.0, 2.0, 2.5, 5.0, 10.0):
        if raw <= m * base:
            return m * base
    return 10 * base


def _clean_range_text(text):
    """Strip HTML tags/entities from a range string for compact display."""
    if not text:
        return ''
    s = re.sub(r'<[^>]+>', ' ', str(text))
    s = _unescape(s)
    return re.sub(r'\s+', ' ', s).strip()


def _range_age_label(r):
    """Approximate age span for one range row, e.g. '0-150 yrs'."""
    try:
        from modules.tests.ranges import _range_window
        lo_d, hi_d = _range_window(r)
        lo_y = lo_d // 365 if lo_d is not None else None
        hi_y = hi_d // 365 if hi_d is not None else None
        if lo_y is not None and hi_y is not None and lo_y > hi_y:
            return ''  # inverted bounds in source data — no label
        if lo_y is not None and hi_y is not None and hi_y < 200:
            return f'{lo_y}-{hi_y} yrs'
        if lo_y is not None and lo_y > 0:
            return f'>{lo_y} yrs'
        if hi_y is not None and hi_y < 200:
            return f'<{hi_y} yrs'
    except Exception:
        pass
    return ''


def _range_is_slab(r):
    """True when the row is a gender- or age-differentiated tier."""
    g = (getattr(r, 'gender', '') or 'any').strip().lower()
    return g in ('male', 'female') or bool(_range_age_label(r))


def _range_lines(test):
    """Slab reference ranges for the left column of the graph block.

    Returns one compact 'Label: min - max' line per differentiated tier
    (gender/age slabs). Rows are grouped by identical range text so
    Male/Female tiers sharing a range collapse to 'Male/Female: ...', and
    generic 'any'-gender fallback rows are excluded whenever real slabs
    exist. Returns [] for single standard ranges — those are summarized
    by the Low/Normal/High legend under the chart instead."""
    rows = [r for r in (getattr(test, 'reference_ranges', None) or [])
            if getattr(r, 'is_active', True)]
    rows.sort(key=lambda r: (r.sort_order or 0, r.id or 0))
    slabs = [r for r in rows if _range_is_slab(r)]
    if not slabs:
        return []

    groups = {}
    order_keys = []
    for r in slabs:
        txt = _clean_range_text(getattr(r, 'range_text', ''))
        if not txt:
            continue
        age = _range_age_label(r)
        g = (getattr(r, 'gender', '') or 'any').strip().lower()
        gl = {'male': 'Male', 'female': 'Female'}.get(g, '')
        key = (txt, age)
        if key not in groups:
            groups[key] = {'genders': [], 'text': txt, 'age': age}
            order_keys.append(key)
        if gl and gl not in groups[key]['genders']:
            groups[key]['genders'].append(gl)

    out = []
    for key in order_keys:
        g = groups[key]
        gtxt = '/'.join(g['genders']) if g['genders'] else 'All'
        prefix = ' · '.join(p for p in (gtxt, g['age']) if p)
        out.append(f'{prefix}: {g["text"]}' if prefix else g['text'])
    return out


def graph_params(test, value, order, item=None, trend=None):
    """Return a dict describing the graphical block, or None when the
    test is not graph-enabled or lacks a numeric result + reference range.
    `trend` is an optional dict from modules.reports.trends.trend_for —
    when present the chart plots historical points across the X axis."""
    if test is None or not getattr(test, 'show_result_graph', False):
        return None

    v = result_number(value)
    if v is None:
        return None

    try:
        meta = range_meta_for_order(test, order, item) or {}
    except Exception:
        meta = {}
    ref_lo = meta.get('min')
    ref_hi = meta.get('max')
    if ref_lo is None and ref_hi is None:
        return None

    # ---- status ----
    if ref_hi is not None and v > ref_hi:
        status = 'high'
    elif ref_lo is not None and v < ref_lo:
        status = 'low'
    else:
        status = 'normal'

    # ---- axis: cover reference range + result with padding, snapped to
    # nice tick steps ----
    lo_raw = min(x for x in (ref_lo, v) if x is not None)
    hi_raw = max(x for x in (ref_hi, v) if x is not None)
    span_raw = hi_raw - lo_raw
    pad = span_raw * 0.2 if span_raw > 0 else (abs(v) * 0.1 or 1.0)
    step = _nice_step((span_raw + 2 * pad) / 5.0)
    axis_min = math.floor((lo_raw - pad) / step) * step
    axis_max = math.ceil((hi_raw + pad) / step) * step
    if axis_max <= axis_min:
        axis_max = axis_min + step
    span = axis_max - axis_min

    ticks = []
    t = axis_min
    while t <= axis_max + step * 1e-6:
        ticks.append(round(t, 10))
        t += step

    def _frac(x):
        return (x - axis_min) / span

    # ---- zones (only where a real reference bound exists) ----
    zones = []
    if ref_lo is not None and axis_min < ref_lo:
        zones.append({
            'key': 'low', 'from': axis_min, 'to': ref_lo,
            'color': ZONE_COLORS['low'],
            'label': f'Low (<{_fmt(ref_lo)})',
        })
    n_from = ref_lo if ref_lo is not None else axis_min
    n_to = ref_hi if ref_hi is not None else axis_max
    if n_from < n_to:
        if ref_lo is not None and ref_hi is not None:
            nlabel = f'Normal ({_fmt(ref_lo)} - {_fmt(ref_hi)})'
        elif ref_hi is not None:
            nlabel = f'Normal (<= {_fmt(ref_hi)})'
        else:
            nlabel = f'Normal (>= {_fmt(ref_lo)})'
        zones.append({
            'key': 'normal', 'from': n_from, 'to': n_to,
            'color': ZONE_COLORS['normal'], 'label': nlabel,
        })
    if ref_hi is not None and ref_hi < axis_max:
        zones.append({
            'key': 'high', 'from': ref_hi, 'to': axis_max,
            'color': ZONE_COLORS['high'],
            'label': f'High (>{_fmt(ref_hi)})',
        })

    badge_frac = _frac(v)
    badge_frac = max(0.02, min(0.98, badge_frac))

    value_text = (_fmt(v) if isinstance(value, (int, float))
                  else (str(value).strip()
                        if len(str(value).strip()) <= 14
                        else _fmt(v)))

    # ---- range display ----
    # The area under the test name stays empty for every test; range
    # info is summarized by the Low/Normal/High legend under the chart.
    rl = []
    legend = [{'kind': 'zone', 'label': z['label']} for z in zones]

    unit = (meta.get('unit') or getattr(test, 'unit', '') or '').strip()
    refnote = (getattr(test, 'reference_note', '') or '').strip()

    order_code = getattr(order, 'order_code', '') or ''
    report_date = ''
    created = getattr(order, 'created_at', None)
    if created is not None:
        try:
            report_date = created.strftime('%d-%b-%Y %I:%M %p')
        except Exception:
            report_date = str(created)

    gp = {
        'test': test,
        'name': getattr(test, 'name', '') or '',
        'desc': (getattr(test, 'clinical_description', '') or '').strip(),
        'refnote': refnote,
        'value': v,
        'value_text': value_text,
        'ref_lo': ref_lo,
        'ref_hi': ref_hi,
        'legend': legend,
        'unit': unit,
        'status': status,
        'status_label': STATUS_LABELS[status],
        'status_color': STATUS_COLORS[status],
        'axis_min': axis_min,
        'axis_max': axis_max,
        'span': span,
        'ticks': ticks,
        'tick_labels': [_fmt(t) for t in ticks],
        'zones': zones,
        'badge_frac': badge_frac,
        'order_code': order_code,
        'report_date': report_date,
        'range_lines': rl,
        'trend': trend,
    }
    pts = (trend or {}).get('points') or []
    gp['svg'] = trend_chart_svg(gp, trend) if pts else chart_svg(gp)
    return gp


# ------------------------------------------------------------------
# SVG chart (HTML report) — viewBox units, scales to container width
# ------------------------------------------------------------------
_SVG_W = 380
_SVG_H = 132
_PLOT = dict(x0=38.0, x1=368.0, y0=10.0, y1=104.0)   # y0=top, y1=bottom


def _y_of(frac_from_min, gp):
    """SVG y for a value given its fraction along the axis (0=min,1=max)."""
    return _PLOT['y1'] - frac_from_min * (_PLOT['y1'] - _PLOT['y0'])


def chart_svg(gp):
    """Center-column chart: y-axis ticks, low/normal/high zones, badge."""
    x0, x1 = _PLOT['x0'], _PLOT['x1']
    y0, y1 = _PLOT['y0'], _PLOT['y1']
    pw = x1 - x0
    ph = y1 - y0

    def frac(v):
        return (v - gp['axis_min']) / gp['span']

    parts = [
        f'<svg class="rg-chart" viewBox="0 0 {_SVG_W} {_SVG_H}" '
        f'xmlns="http://www.w3.org/2000/svg" role="img">',
        # plot frame — plain white, monochrome line work only
        f'<rect x="{x0}" y="{y0}" width="{pw}" height="{ph}" fill="#FFFFFF" '
        f'stroke="#6B7280" stroke-width="1.2"/>',
    ]

    # gridlines + black y tick labels
    for tv, tl in zip(gp['ticks'], gp['tick_labels']):
        gy = _y_of(frac(tv), gp)
        parts.append(
            f'<line x1="{x0}" y1="{gy:.2f}" x2="{x1}" y2="{gy:.2f}" '
            f'stroke="#D1D5DB" stroke-width="1"/>'
        )
        parts.append(
            f'<text x="{x0 - 5}" y="{gy + 3:.2f}" text-anchor="end" '
            f'font-size="9" fill="#111827" font-family="Arial,Helvetica,sans-serif">'
            f'{tl}</text>'
        )

    # dashed black reference-limit boundary lines + edge labels
    for rval, rlabel, prefer in (
            (gp.get('ref_lo'), f'Low Limit: {_fmt(gp.get("ref_lo"))}', 'below'),
            (gp.get('ref_hi'), f'High Limit: {_fmt(gp.get("ref_hi"))}', 'above')):
        if rval is None:
            continue
        ry = _y_of(frac(rval), gp)
        parts.append(
            f'<line x1="{x0}" y1="{ry:.2f}" x2="{x1}" y2="{ry:.2f}" '
            f'stroke="#374151" stroke-width="1.5" stroke-dasharray="5,3"/>'
        )
        # keep the label inside the plot, on the roomier side of the line
        if prefer == 'below':
            ly = ry + 9 if ry + 12 <= y1 else ry - 5
        else:
            ly = ry - 5 if ry - 8 >= y0 else ry + 9
        parts.append(
            f'<text x="{x1 - 4}" y="{ly:.2f}" text-anchor="end" '
            f'font-size="8" fill="#374151" font-family="Arial,Helvetica,sans-serif">'
            f'{rlabel}</text>'
        )

    # patient result — solid bold black line + centered white pill
    ry = _y_of(gp['badge_frac'], gp)
    parts.append(
        f'<line x1="{x0}" y1="{ry:.2f}" x2="{x1}" y2="{ry:.2f}" '
        f'stroke="#000000" stroke-width="2"/>'
    )
    pill_w, pill_h = 48.0, 15.0
    pcx = (x0 + x1) / 2
    parts.append(
        f'<rect x="{pcx - pill_w / 2:.2f}" y="{ry - pill_h / 2:.2f}" '
        f'width="{pill_w}" height="{pill_h}" rx="3" fill="#FFFFFF" '
        f'stroke="#000000" stroke-width="1.5"/>'
    )
    parts.append(
        f'<text x="{pcx:.2f}" y="{ry + 3.6:.2f}" text-anchor="middle" '
        f'font-size="10" font-weight="bold" fill="#000000" '
        f'font-family="Arial,Helvetica,sans-serif">{_xesc(gp["value_text"])}</text>'
    )

    parts.append('</svg>')
    return Markup(''.join(parts))


# ------------------------------------------------------------------
# Trend chart (HTML report) — same value scale as chart_svg, plus
# historical points plotted chronologically across the X axis.
# ------------------------------------------------------------------
_TT_W = 560
_TT_H = 150
_TT_PLOT = dict(x0=48.0, x1=552.0, y0=14.0, y1=104.0)  # y0=top, y1=bottom
_ACCENT = '#1E3A8A'


def _tt_frac(v, gp):
    return (v - gp['axis_min']) / gp['span']


def _tt_y(v, gp):
    f = max(0.0, min(1.0, _tt_frac(v, gp)))
    return _TT_PLOT['y1'] - f * (_TT_PLOT['y1'] - _TT_PLOT['y0'])


def trend_chart_svg(gp, tr):
    """Zone-band chart with a chronological trend line + per-point pills.

    Y axis = this parameter's own min/max scale (never shared). X axis =
    result dates, oldest -> newest; the current result is the right-most
    point and gets the highlighted badge."""
    x0, x1 = _TT_PLOT['x0'], _TT_PLOT['x1']
    y0, y1 = _TT_PLOT['y0'], _TT_PLOT['y1']
    pw = x1 - x0

    pts = list((tr or {}).get('points') or [])
    dates = list((tr or {}).get('dates') or [])
    n = len(pts)

    parts = [
        f'<svg class="rg-chart rg-trend" viewBox="0 0 {_TT_W} {_TT_H}" '
        f'xmlns="http://www.w3.org/2000/svg" role="img">',
    ]

    # reference-zone bands (subtle tints)
    for z in gp.get('zones') or []:
        zy_hi = _tt_y(z['to'], gp)
        zy_lo = _tt_y(z['from'], gp)
        if zy_lo <= zy_hi:
            continue
        parts.append(
            f'<rect x="{x0}" y="{zy_hi:.2f}" width="{pw}" '
            f'height="{zy_lo - zy_hi:.2f}" fill="{z["color"]}" fill-opacity="0.30"/>'
        )

    # plot frame
    parts.append(
        f'<rect x="{x0}" y="{y0}" width="{pw}" height="{y1 - y0}" fill="#FFFFFF" '
        f'stroke="#6B7280" stroke-width="1.2"/>'
    )

    # gridlines + y tick labels
    for tv, tl in zip(gp['ticks'], gp['tick_labels']):
        gy = _tt_y(tv, gp)
        parts.append(
            f'<line x1="{x0}" y1="{gy:.2f}" x2="{x1}" y2="{gy:.2f}" '
            f'stroke="#D1D5DB" stroke-width="1"/>'
        )
        parts.append(
            f'<text x="{x0 - 5}" y="{gy + 3:.2f}" text-anchor="end" '
            f'font-size="9" fill="#111827" font-family="Arial,Helvetica,sans-serif">'
            f'{tl}</text>'
        )

    # dashed reference-limit boundary lines + edge labels
    for rval, rlabel, prefer in (
            (gp.get('ref_lo'), f'Low Limit: {_fmt(gp.get("ref_lo"))}', 'below'),
            (gp.get('ref_hi'), f'High Limit: {_fmt(gp.get("ref_hi"))}', 'above')):
        if rval is None:
            continue
        ry = _tt_y(rval, gp)
        parts.append(
            f'<line x1="{x0}" y1="{ry:.2f}" x2="{x1}" y2="{ry:.2f}" '
            f'stroke="#374151" stroke-width="1.5" stroke-dasharray="5,3"/>'
        )
        if prefer == 'below':
            ly = ry + 9 if ry + 12 <= y1 else ry - 5
        else:
            ly = ry - 5 if ry - 8 >= y0 else ry + 9
        parts.append(
            f'<text x="{x1 - 4}" y="{ly:.2f}" text-anchor="end" '
            f'font-size="8" fill="#374151" font-family="Arial,Helvetica,sans-serif">'
            f'{rlabel}</text>'
        )

    # x positions — evenly spaced; a lone point sits centered
    if n == 1:
        xs = [(x0 + x1) / 2]
    else:
        xs = [x0 + i * pw / (n - 1) for i in range(n)]
    coords = [(_tt_y(v, gp), x) for v, x in zip(pts, xs)]

    # trend polyline (skip when only the current point exists)
    if n > 1:
        pl = ' '.join(f'{x:.2f},{y:.2f}' for y, x in coords)
        parts.append(
            f'<polyline points="{pl}" fill="none" stroke="{_ACCENT}" '
            f'stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>'
        )

    # per-point markers + value labels
    for i, (py, px) in enumerate(coords):
        is_cur = (i == n - 1)
        if is_cur:
            parts.append(
                f'<circle cx="{px:.2f}" cy="{py:.2f}" r="5" fill="{_ACCENT}"/>'
            )
        else:
            parts.append(
                f'<circle cx="{px:.2f}" cy="{py:.2f}" r="3.4" fill="#FFFFFF" '
                f'stroke="{_ACCENT}" stroke-width="1.6"/>'
            )
        lbl = _fmt(pts[i])
        ly = py - 9 if py - 12 >= y0 else py + 14
        parts.append(
            f'<text x="{px:.2f}" y="{ly:.2f}" text-anchor="middle" '
            f'font-size="8" font-weight="bold" fill="{_ACCENT}" '
            f'font-family="Arial,Helvetica,sans-serif">{lbl}</text>'
        )

    # current-result pill — clamped inside the plot
    pill_w = max(34.0, len(gp['value_text']) * 6.8 + 16.0)
    pill_h = 16.0
    cpx, cpy = coords[-1][1], coords[-1][0]
    cpx = max(x0 + pill_w / 2 + 2, min(x1 - pill_w / 2 - 2, cpx))
    parts.append(
        f'<rect x="{cpx - pill_w / 2:.2f}" y="{cpy - pill_h / 2:.2f}" '
        f'width="{pill_w:.2f}" height="{pill_h}" rx="3" fill="#FFFFFF" '
        f'stroke="{_ACCENT}" stroke-width="1.8"/>'
    )
    parts.append(
        f'<text x="{cpx:.2f}" y="{cpy + 3.8:.2f}" text-anchor="middle" '
        f'font-size="10.5" font-weight="bold" fill="{_ACCENT}" '
        f'font-family="Arial,Helvetica,sans-serif">{_xesc(gp["value_text"])}</text>'
    )

    # x-axis baseline + date labels
    parts.append(
        f'<line x1="{x0}" y1="{y1}" x2="{x1}" y2="{y1}" '
        f'stroke="#6B7280" stroke-width="1"/>'
    )
    for i, (px, d) in enumerate(zip(xs, dates)):
        if not d:
            continue
        parts.append(
            f'<text x="{px:.2f}" y="{y1 + 14}" text-anchor="middle" '
            f'font-size="8" fill="#374151" font-family="Arial,Helvetica,sans-serif">'
            f'{_xesc(d)}</text>'
        )

    parts.append('</svg>')
    return Markup(''.join(parts))
