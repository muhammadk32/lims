"""Graphical (clinical-chemistry style) result block.

Shared by the HTML report template (SVG) and the ReportLab PDF builder
(canvas flowable). Enabled per-test via Test.show_result_graph.
"""
import math
import re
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


def graph_params(test, value, order, item=None):
    """Return a dict describing the graphical block, or None when the
    test is not graph-enabled or lacks a numeric result + reference range."""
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

    # ---- monochrome legend: Low / Normal / High range segments ----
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
    }
    gp['svg'] = chart_svg(gp)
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
