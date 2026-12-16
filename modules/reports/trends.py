"""Longitudinal trend data for report graphs (numeric tests only)."""
import re

from modules.tests.ranges import resolve_range_for_order

_NUM_RE = re.compile(r'-?\d+(?:\.\d+)?')
_RANGE_RE = re.compile(r'(-?\d+(?:\.\d+)?)\s*(?:-|–|to)\s*(-?\d+(?:\.\d+)?)', re.I)


def numeric_value(s):
    """Extract the first number from a result string, or None."""
    if s is None:
        return None
    m = _NUM_RE.search(str(s))
    if not m:
        return None
    try:
        return float(m.group(0))
    except (TypeError, ValueError):
        return None


def range_bounds(range_text):
    """Return (lo, hi) floats parsed from a reference-range string."""
    if not range_text:
        return (None, None)
    m = _RANGE_RE.search(str(range_text))
    if not m:
        return (None, None)
    try:
        return (float(m.group(1)), float(m.group(2)))
    except (TypeError, ValueError):
        return (None, None)


def _point_label(d):
    """Short axis label for a trend point's date."""
    try:
        return d.strftime('%d-%b-%y')
    except Exception:
        s = str(d or '')
        return s[:10] if s else ''


def trend_for(test, order, result_value, previous_map):
    """Build a normalized trend dict for one test, or None if not numeric."""
    if test is None:
        return None
    current = numeric_value(result_value)
    if current is None:
        return None

    key = (getattr(test, 'name', '') or '').lower()
    priors = (previous_map or {}).get(key, [])

    # previous_map is newest-first -> reverse to chronological, then append current
    vals = []
    dates = []
    for d, v in reversed(priors):
        nv = numeric_value(v)
        if nv is not None:
            vals.append(nv)
            dates.append(_point_label(d))
    vals.append(current)
    dates.append(_point_label(getattr(order, 'created_at', None)))
    vals = vals[-4:]
    dates = dates[-4:]

    lo = hi = None
    try:
        lo, hi = range_bounds(resolve_range_for_order(test, order))
    except Exception:
        lo = hi = None

    nums = list(vals) + [x for x in (lo, hi) if x is not None]
    if not nums:
        return None
    vmin = min(nums)
    vmax = max(nums)
    if vmax <= vmin:
        vmax = vmin + 1.0

    return {
        'points': vals,
        'dates': dates,
        'lo': lo,
        'hi': hi,
        'vmin': vmin,
        'vmax': vmax,
    }


def build_trends(order, previous_map):
    """Return {test_name_lower: trend_dict} for every numeric test in the order."""
    out = {}
    if not order:
        return out

    def _add(test, value):
        if not test:
            return
        k = (getattr(test, 'name', '') or '').lower()
        if k in out:
            return
        tr = trend_for(test, order, value, previous_map)
        if tr:
            out[k] = tr

    for item in (getattr(order, 'top_level_items', None) or []):
        _add(getattr(item, 'test', None), getattr(item, 'result_value', None))
        for ch in (getattr(item, 'children', None) or []):
            _add(getattr(ch, 'test', None), getattr(ch, 'result_value', None))
    return out


def render_trend_svg(tr, w=120, h=36):
    """Render a trend dict as a small SVG time-series line chart (HTML report)."""
    if not tr:
        return ''
    pts = tr.get('points') or []
    n = len(pts)
    if not n:
        return ''

    ml, mr, mt, mb = 16, 6, 5, 7
    pw = w - ml - mr
    ph = h - mt - mb
    vmin = tr.get('vmin', 0)
    vmax = tr.get('vmax', 1)
    span = (vmax - vmin) or 1.0

    def _x(i):
        return ml + (i * pw / (n - 1) if n > 1 else pw / 2)

    def _y(v):
        return mt + ph - ((v - vmin) / span) * ph

    coords = [(_x(i), _y(v)) for i, v in enumerate(pts)]
    lo, hi = tr.get('lo'), tr.get('hi')

    parts = [
        f'<svg class="rep-mini-graph" viewBox="0 0 {w} {h}" role="img" aria-label="Result trend chart">'
    ]

    if lo is not None and hi is not None:
        y_hi = _y(hi)
        y_lo = _y(lo)
        parts.append(
            f'<rect x="{ml:.1f}" y="{y_hi:.1f}" width="{pw:.1f}" '
            f'height="{max(y_lo - y_hi, 0):.1f}" fill="#d1e7dd"/>'
        )

    # axes
    parts.append(f'<line x1="{ml}" y1="{mt}" x2="{ml}" y2="{mt + ph}" stroke="#adb5bd" stroke-width="0.6"/>')
    parts.append(f'<line x1="{ml}" y1="{mt + ph}" x2="{w - mr}" y2="{mt + ph}" stroke="#adb5bd" stroke-width="0.6"/>')

    if n > 1:
        pts_str = ' '.join(f'{x:.1f},{y:.1f}' for x, y in coords)
        parts.append(f'<polyline points="{pts_str}" fill="none" stroke="#0d6efd" stroke-width="1.6"/>')

    for i, (x, y) in enumerate(coords):
        is_cur = (i == n - 1)
        color = '#0d6efd' if is_cur else '#6c757d'
        r = 2.6 if is_cur else 1.8
        parts.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r}" fill="{color}"/>')

    # current value label above the last point
    cx, cy = coords[-1]
    parts.append(
        f'<text x="{cx:.1f}" y="{max(cy - 4, mt):.1f}" text-anchor="middle" '
        f'font-size="6" font-weight="700" fill="#0d6efd">{pts[-1]:.1f}</text>'
    )

    # y-axis min/max labels
    parts.append(f'<text x="{ml - 2}" y="{mt + 3}" text-anchor="end" font-size="5" fill="#6c757d">{vmax:.4g}</text>')
    parts.append(f'<text x="{ml - 2}" y="{mt + ph}" text-anchor="end" font-size="5" fill="#6c757d">{vmin:.4g}</text>')

    parts.append('</svg>')
    return ''.join(parts)
