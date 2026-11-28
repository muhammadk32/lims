"""Shared helpers for report-table rendering.

Sorting, range resolution, HTML sanitizing, color normalization, result
flagging, and qualitative-result detection — used by results_table and the
PCR/histopathology blocks.
"""
import re

from modules.tests.ranges import resolve_range_for_order as _rrfo_raw


def _sorted_children(item):
    """Sort an item's children by the panel's saved sort_order."""
    if not getattr(item, 'children', None):
        return []
    try:
        from modules.tests.models import PanelParameter
        links = (PanelParameter.query
                 .filter_by(panel_id=item.test_id)
                 .order_by(PanelParameter.sort_order.asc())
                 .all())
        order_map = {link.test_id: link.sort_order for link in links}
        return sorted(item.children, key=lambda c: order_map.get(c.test_id, 9999))
    except Exception:
        return item.children



def _rrfo(test, order):
    """Wrap resolve_range_for_order: strip all HTML, return plain text.

    Handles the common case where the stored range is a Word-paste blob:
    - Truncated HTML fragments like '<p class="MsoNormal" ...>Interprer'
    - Full HTML with prose + numbers
    - Clean text ranges like '10 - 140'

    Strategy:
      1. If raw is already a plain range, return it.
      2. If raw is HTML/prose garbage, try to extract 'num - num' pattern.
      3. If nothing usable found, return '-'.
    """
    try:
        raw = _rrfo_raw(test, order)
    except Exception:
        return '-'
    if not raw:
        return '-'
    import re as _r
    s = str(raw).strip()

    # Fast path: already a clean short range
    if len(s) <= 40 and not s.startswith('<') and _r.search(r'\d', s):
        s_clean = _r.sub(r'\s+', ' ', s).strip()
        return s_clean or '-'

    # Try to extract a numeric range from anywhere in the raw string first
    # (works even when HTML is truncated mid-tag)
    range_match = _r.search(r'\d+(?:\.\d+)?\s*[-–]\s*\d+(?:\.\d+)?', s)
    if range_match:
        return range_match.group(0).strip()

    # Fall back: strip HTML tags and inspect what's left
    stripped = _r.sub(r'<[^>]*>', '', s)
    stripped = _r.sub(r'<[^>]*$', '', stripped)
    stripped = stripped.replace('<', '').replace('>', '')
    stripped = _r.sub(r'\s+', ' ', stripped).strip()

    # If the stripped text contains prose markers or is truncated, it is junk
    junk_markers = (
        'Interprer', 'Interpretation', 'MsoNormal', 'font-',
        'color:', 'face=', 'style=',
    )
    if any(j.lower() in stripped.lower() for j in junk_markers):
        return '-'

    # Truncated HTML (started with <p but no </p>)
    if s.startswith('<') and '</' not in s:
        return '-'

    return stripped or '-'


def _sanitize_para(html):
    """Clean up HTML fragments that break reportlab's paragraph parser.

    - Removes <p> with only <br> inside
    - Strips trailing <br> before closing </p>
    - Collapses multiple consecutive <br> to one
    """
    if not html:
        return ''
    import re
    s = str(html)
    # empty <p>...</p> with only whitespace or brs
    s = re.sub(r'<p>\s*(?:<br\s*/?>\s*)*</p>', '', s, flags=re.I)
    # brs before </p>
    s = re.sub(r'(?:<br\s*/?>\s*)+</p>', '</p>', s, flags=re.I)
    # brs right after <p>
    s = re.sub(r'<p>\s*(?:<br\s*/?>\s*)+', '<p>', s, flags=re.I)
    # collapse runs
    s = re.sub(r'(?:<br\s*/?>\s*){3,}', '<br/>', s, flags=re.I)
    return s.strip()


_PDF_NAMED_COLORS = {
    'black': '#000000', 'white': '#ffffff', 'red': '#ff0000',
    'green': '#008000', 'blue': '#0000ff', 'gray': '#808080',
    'grey': '#808080', 'maroon': '#800000', 'navy': '#000080',
    'teal': '#008080', 'olive': '#808000', 'purple': '#800080',
    'orange': '#ffa500', 'yellow': '#ffff00', 'silver': '#c0c0c0',
}


def _norm_pdf_color(c):
    """Normalise a CSS color to #rrggbb for ReportLab <font color>."""
    c = (c or '').strip().strip('"\'')
    if not c:
        return None
    if c.lower().startswith('rgb'):
        nums = re.findall(r'[\d.]+', c)[:3]
        if len(nums) == 3:
            return '#%02x%02x%02x' % tuple(
                max(0, min(255, int(round(float(n))))) for n in nums)
        return None
    if re.fullmatch(r'#[0-9a-fA-F]{3}', c):
        return '#' + ''.join(ch * 2 for ch in c[1:])
    if re.fullmatch(r'#[0-9a-fA-F]{6}(?:[0-9a-fA-F]{2})?', c):
        return c[:7]
    return _PDF_NAMED_COLORS.get(c.lower())


def _flag_result(normal_range, result_value):
    """Return 'normal' | 'abnormal' | 'unknown'."""
    try:
        from modules.results.validators import check_result
        return check_result(normal_range, result_value)
    except Exception:
        return 'unknown'


_QUALITATIVE_TERMS = {
    'negative', 'positive', 'reactive', 'non reactive', 'nonreactive',
    'detected', 'not detected', 'borderline', 'equivocal',
    'indeterminate', 'invalid', 'weak positive', 'weak negative',
    'weakly positive', 'weakly negative', 'weakly reactive',
    'weakly non reactive', 'weakly nonreactive',
    'negative positive', 'positive negative',
}
_NON_TABULAR_FORMATS = {
    'pcr', 'pcr_quant', 'molecular', 'culture', 'culture_sensitivity',
    'histopath', 'histopathology', 'histo', 'microscopy',
}


def _qualitative_norm(value):
    return re.sub(
        r'\s+', ' ',
        re.sub(r'[^a-z0-9]+', ' ', str(value or '').lower())
    ).strip()


def _is_qualitative_value(value):
    norm = _qualitative_norm(value)
    if not norm:
        return False
    if norm in _QUALITATIVE_TERMS:
        return True
    parts = [p for p in re.split(r'[/,;|]+', str(value or '')) if p.strip()]
    return bool(parts) and all(
        _qualitative_norm(part) in _QUALITATIVE_TERMS for part in parts
    )


def _emptyish_report_value(value):
    if value is None:
        return True
    s = str(value).strip()
    if not s or s.lower() in {'-', '—', '–', '―', 'n/a', 'na', 'none'}:
        return True
    return _is_qualitative_value(s)


def _is_qualitative_panel(item, order):
    """True when every rendered child looks like a qualitative result."""
    panel_test = getattr(item, 'test', None)
    panel_fmt = (getattr(panel_test, 'result_format', '') or '').lower()
    if panel_fmt in _NON_TABULAR_FORMATS:
        return False

    rows = [c for c in _sorted_children(item) if getattr(c, 'test', None)]
    if not rows:
        return False

    for child in rows:
        test = child.test
        fmt = (getattr(test, 'result_format', '') or '').lower()
        if fmt in _NON_TABULAR_FORMATS:
            return False
        if fmt == 'qualitative' or _is_qualitative_value(
                getattr(child, 'result_value', None)):
            continue
        try:
            range_text = _rrfo(test, order)
        except Exception:
            range_text = '-'
        if (_emptyish_report_value(getattr(test, 'unit', None))
                and _emptyish_report_value(range_text)):
            continue
        return False
    return True
