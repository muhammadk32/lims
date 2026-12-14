"""
modules/tests/ranges.py
Reference-range resolution + evaluation.
Aligned with Patient model:
    gender          -> 'Male' / 'Female' / 'Other'
    age             -> int (preferred)
    date_of_birth   -> Date (fallback)
"""
from __future__ import annotations
import re
from datetime import date
from types import SimpleNamespace


# ---------------- CONFIG ----------------
PATIENT_GENDER_FIELD = 'gender'
PATIENT_AGE_FIELD    = 'age'              # integer age, preferred
PATIENT_DOB_FIELD    = 'date_of_birth'    # fallback if age is None
# ----------------------------------------

# Age units -> days. Case-insensitive; covers the AdamLab-style units
# used on both Patient.age_unit and TestReferenceRange.age_*_unit.
_UNIT_DAYS = {
    'd': 1, 'day': 1, 'days': 1,
    'w': 7, 'wk': 7, 'wks': 7, 'week': 7, 'weeks': 7,
    'm': 30, 'mo': 30, 'month': 30, 'months': 30,
    'y': 365, 'yr': 365, 'yrs': 365, 'year': 365, 'years': 365,
}


def _unit_days(unit):
    return _UNIT_DAYS.get(str(unit or '').strip().lower())


def _as_date(dob):
    """Coerce a DOB-ish value (date/datetime/ISO str) to date, else None."""
    if not dob:
        return None
    if isinstance(dob, str):
        try:
            return date.fromisoformat(dob[:10])
        except ValueError:
            return None
    try:
        return dob.date() if hasattr(dob, 'date') else dob
    except Exception:
        return None


def _norm_gender(g):
    if not g:
        return 'any'
    g = str(g).strip().lower()
    if g in ('m', 'male'):
        return 'male'
    if g in ('f', 'female'):
        return 'female'
    # 'both', 'all', 'any', 'other', '' -> gender-neutral
    return 'any'


def patient_age_years(patient):
    """Return patient age in whole years, or None."""
    if patient is None:
        return None

    # Prefer stored integer age
    if PATIENT_AGE_FIELD:
        v = getattr(patient, PATIENT_AGE_FIELD, None)
        try:
            if v is not None and str(v).strip() != '':
                return int(v)
        except (TypeError, ValueError):
            pass

    # Fallback: compute from DOB
    d = _as_date(getattr(patient, PATIENT_DOB_FIELD, None))
    if d:
        today = date.today()
        return today.year - d.year - ((today.month, today.day) < (d.month, d.day))

    # Last resort: explicit age_value/age_unit -> days -> years
    days = patient_age_days(patient)
    if days is not None:
        return days // 365
    return None



def patient_age_days(patient):
    """Return patient age in days.

    Priority: explicit age_value+age_unit -> DOB (exact) -> age (years).
    Units are matched case-insensitively ('Days', 'Months', 'Years', ...).
    """
    if patient is None:
        return None
    v = getattr(patient, 'age_value', None)
    u = getattr(patient, 'age_unit', None)
    if v is not None:
        try:
            mult = _unit_days(u)
            if mult:
                return int(v) * mult
            if not u:
                return int(v) * 365  # unit-less age_value -> years
        except (TypeError, ValueError):
            pass
    d = _as_date(getattr(patient, PATIENT_DOB_FIELD, None))
    if d:
        return (date.today() - d).days
    a = getattr(patient, PATIENT_AGE_FIELD, None)
    try:
        if a is not None and str(a).strip() != '':
            return int(a) * 365
    except (TypeError, ValueError):
        pass
    return None


def patient_gender(patient):
    if patient is None:
        return 'any'
    return _norm_gender(getattr(patient, PATIENT_GENDER_FIELD, None))


def _bound_days(value, unit, years, days):
    """Resolve ONE age bound to days.

    Priority: unit-aware value+unit -> legacy years -> legacy days.
    Returns None when the bound is unset (treated as 0 / infinity
    by the caller's inclusive comparisons).
    """
    if value is not None:
        try:
            mult = _unit_days(unit)
            if mult is None and not unit:
                mult = 365  # unit-less bound value -> years
            if mult:
                return int(value) * mult
        except (TypeError, ValueError):
            pass
    if years is not None:
        try:
            return int(years) * 365
        except (TypeError, ValueError):
            pass
    if days is not None:
        try:
            return int(days)
        except (TypeError, ValueError):
            pass
    return None


def _range_window(rng):
    """(min_days, max_days) for a TestReferenceRange; None = unbounded."""
    lo = _bound_days(getattr(rng, 'age_min_value', None),
                     getattr(rng, 'age_min_unit', None),
                     getattr(rng, 'age_min_years', None),
                     getattr(rng, 'age_min_days', None))
    hi = _bound_days(getattr(rng, 'age_max_value', None),
                     getattr(rng, 'age_max_unit', None),
                     getattr(rng, 'age_max_years', None),
                     getattr(rng, 'age_max_days', None))
    return lo, hi


def _has_age_bounds(rng):
    lo, hi = _range_window(rng)
    return lo is not None or hi is not None


def _age_days_ok(rng, days):
    """Inclusive day-window check for age-bounded rows.

    Unbounded rows return False here (they are the fallback tier).
    A bounded row never matches when the patient age is unknown.
    """
    lo, hi = _range_window(rng)
    if lo is None and hi is None:
        return False
    if days is None:
        return False
    if lo is not None and days < lo:
        return False
    if hi is not None and days > hi:
        return False
    return True


def _active_rows(test):
    rows = [r for r in getattr(test, 'reference_ranges', []) if r.is_active]
    rows.sort(key=lambda r: (r.sort_order or 0, r.id or 0))
    return rows


def _pick_rows(rows, gender, days):
    """Shared matcher. Priority (bounded beats unbounded per gender tier):
      1. exact gender   + age window match
      2. 'any'  gender  + age window match
      3. exact gender   + unbounded (general) range
      4. 'any'  gender  + unbounded (general) range
    """
    g = _norm_gender(gender)
    gender_order = [g] if g == 'any' else [g, 'any']

    for want_gender in gender_order:
        for r in rows:
            if _norm_gender(r.gender) == want_gender and _age_days_ok(r, days):
                return r
    for want_gender in gender_order:
        for r in rows:
            if _norm_gender(r.gender) == want_gender and not _has_age_bounds(r):
                return r
    return None


def pick_range(test, gender, age):
    """Resolve a TestReferenceRange from (gender, age-in-years)."""
    if test is None:
        return None
    try:
        days = int(float(age)) * 365 if age is not None else None
    except (TypeError, ValueError):
        days = None
    return _pick_rows(_active_rows(test), gender, days)


def pick_range_for_patient(test, patient):
    """Resolve a TestReferenceRange for a patient-like object.

    Works on Patient rows AND the order's demographics namespace
    (patient_age_days/patient_gender read plain attributes). All age
    bounds — years, days, or unit-aware value+unit — are compared in
    days with inclusive boundaries.
    """
    if test is None or patient is None:
        return None
    return _pick_rows(_active_rows(test),
                      patient_gender(patient),
                      patient_age_days(patient))

def resolve_range_text(test, gender, age):
    r = pick_range(test, gender, age)
    if r and r.range_text:
        return r.range_text
    return getattr(test, 'normal_range', '') or ''


def resolve_critical(test, gender, age):
    r = pick_range(test, gender, age)
    return r.critical_value if (r and r.critical_value) else None


# -------- numeric evaluation --------

_NUM = r'-?\d+(?:\.\d+)?'
_RANGE_RE = re.compile(rf'({_NUM})\s*(?:-|–|to)\s*({_NUM})', re.IGNORECASE)
_CRIT_RE  = re.compile(rf'([<>]=?)\s*({_NUM})')


def _to_float(s):
    try:
        return float(s)
    except (TypeError, ValueError):
        return None


def _crit_check(v, crit_txt):
    """True when numeric value v crosses a critical-threshold string."""
    if not crit_txt:
        return False
    is_crit = False
    for op, num in _CRIT_RE.findall(crit_txt):
        n = _to_float(num)
        if n is None:
            continue
        if op == '<'  and v <  n: is_crit = True
        if op == '<=' and v <= n: is_crit = True
        if op == '>'  and v >  n: is_crit = True
        if op == '>=' and v >= n: is_crit = True
    return is_crit


def _range_check(v, rng_txt):
    """'normal' | 'abnormal' | 'unknown' for value v vs a range string."""
    if not rng_txt:
        return 'unknown'
    m = _RANGE_RE.search(rng_txt)
    if not m:
        return 'unknown'
    lo, hi = _to_float(m.group(1)), _to_float(m.group(2))
    if lo is None or hi is None:
        return 'unknown'
    return 'normal' if lo <= v <= hi else 'abnormal'


def _pick_for(test, gender, days):
    return _pick_rows(_active_rows(test), gender, days)


def evaluate(test, value, gender, age):
    """
    Returns (flag, is_critical)
      flag        : 'normal' | 'abnormal' | 'unknown'
      is_critical : True if a critical threshold was crossed
    """
    v = _to_float(value)
    if v is None or test is None:
        return ('unknown', False)
    try:
        days = int(float(age)) * 365 if age is not None else None
    except (TypeError, ValueError):
        days = None
    r = _pick_for(test, gender, days)
    crit_txt = r.critical_value if (r and r.critical_value) else None
    rng_txt = (r.range_text if (r and r.range_text)
               else (getattr(test, 'normal_range', '') or ''))
    return (_range_check(v, rng_txt), _crit_check(v, crit_txt))


def evaluate_patient(test, value, patient):
    """Convenience: pass a Patient-like object directly (day-precise)."""
    if test is None or patient is None:
        return ('unknown', False)
    v = _to_float(value)
    if v is None:
        return ('unknown', False)
    r = _pick_for(test, patient_gender(patient), patient_age_days(patient))
    crit_txt = r.critical_value if (r and r.critical_value) else None
    rng_txt = (r.range_text if (r and r.range_text)
               else (getattr(test, 'normal_range', '') or ''))
    return (_range_check(v, rng_txt), _crit_check(v, crit_txt))


# ===== Phase 3: consumer helpers =====
def order_demographics(order):
    """Demographics namespace for range matching.

    Orders freeze patient demographics into patient_* snapshot columns at
    registration; NULL means "legacy row" -> fall back to the live Patient.
    Returns a SimpleNamespace exposing gender/age/age_value/age_unit/
    date_of_birth, or None when there is nothing to match on.
    """
    if order is None:
        return None
    patient = getattr(order, 'patient', None)

    def _snap(col, fallback):
        v = getattr(order, col, None)
        return v if v not in (None, '') else fallback

    return SimpleNamespace(
        gender=_snap('patient_gender', getattr(patient, 'gender', None)),
        age=_snap('patient_age', getattr(patient, 'age', None)),
        age_value=_snap('patient_age_value', getattr(patient, 'age_value', None)),
        age_unit=_snap('patient_age_unit', getattr(patient, 'age_unit', None)),
        date_of_birth=_snap('patient_dob',
                            getattr(patient, 'date_of_birth', None)),
    )


def _result_snapshot(item):
    """Saved reference-range snapshot on the item's Result row, if any.

    Returns {'text','min','max'} or None. Written by save_item_result so
    historical reports keep the range that was resolved at entry time.
    """
    if item is None:
        return None
    res = getattr(item, 'result', None)
    if res is None:
        return None
    txt = getattr(res, 'reference_range', None)
    if not txt:
        return None
    return {'text': str(txt),
            'min': getattr(res, 'ref_min', None),
            'max': getattr(res, 'ref_max', None)}


def resolve_range_for_order(test, order, item=None):
    """
    One-call helper for templates and PDF builders.
    Returns the range string for the order's patient.
    Falls back to test.normal_range if no matching reference range.
    Uses the saved Result snapshot when present, then the order's
    patient_* snapshot columns, then the live Patient record.
    """
    if test is None:
        return ''
    snap = _result_snapshot(item)
    if snap and snap.get('text'):
        return snap['text']
    if order is None:
        return getattr(test, 'normal_range', '') or ''
    patient = order_demographics(order)
    r = pick_range_for_patient(test, patient)
    if r and r.range_text:
        return r.range_text
    # fallback: legacy gender+age lookup, then test.normal_range
    return resolve_range_text(test, patient_gender(patient),
                              patient_age_years(patient))


def evaluate_for_order(test, value, order, item=None):
    """
    Same as evaluate(), but takes an order instead of (gender, age).
    Returns (flag, is_critical). Uses the saved Result snapshot range
    when present so flagging matches what was shown at entry time.
    """
    if test is None or order is None:
        return ('unknown', False)
    v = _to_float(value)
    if v is None:
        return ('unknown', False)
    patient = order_demographics(order)
    r = pick_range_for_patient(test, patient)
    crit_txt = r.critical_value if (r and r.critical_value) else None
    is_crit = _crit_check(v, crit_txt)

    snap = _result_snapshot(item)
    if snap and snap.get('text'):
        rng_txt = snap['text']
    elif r and r.range_text:
        rng_txt = r.range_text
    else:
        rng_txt = getattr(test, 'normal_range', '') or ''
    return (_range_check(v, rng_txt), is_crit)


# ===== Phase 4: combined flag helpers =====
def flag_for_order(test, value, order, item=None):
    """Return 'normal' | 'abnormal' | 'unknown'."""
    flag, _ = evaluate_for_order(test, value, order, item)
    return flag


def critical_for_order(test, value, order, item=None):
    """Return True if the value crosses a critical threshold."""
    _, is_crit = evaluate_for_order(test, value, order, item)
    return is_crit


# ===== Entry-grid helpers: numeric bounds + unit =====

_RANGE_PAIR_RE  = re.compile(r'(-?\d+(?:\.\d+)?)\s*(?:-|–|—|to)\s*(-?\d+(?:\.\d+)?)', re.IGNORECASE)
_RANGE_UPPER_RE = re.compile(r'<\s*=?\s*(-?\d+(?:\.\d+)?)')
_RANGE_LOWER_RE = re.compile(r'>\s*=?\s*(-?\d+(?:\.\d+)?)')


def parse_range_bounds(text):
    """Extract (min, max) floats from a reference-range string.

    Handles '13.5 - 17.5', '< 200', '> 5', 'to' separators and HTML
    debris. Returns (None, None) when no numeric bound is found.
    """
    if not text:
        return None, None
    s = re.sub(r'<[^>]*>', ' ', str(text))
    s = re.sub(r'\s+', ' ', s)
    m = _RANGE_PAIR_RE.search(s)
    if m:
        return _to_float(m.group(1)), _to_float(m.group(2))
    hi = _RANGE_UPPER_RE.search(s)
    if hi:
        return None, _to_float(hi.group(1))
    lo = _RANGE_LOWER_RE.search(s)
    if lo:
        return _to_float(lo.group(1)), None
    return None, None


def range_meta_for_order(test, order, item=None):
    """Return {'min','max','unit','text','display','normal'} for the entry grid.

    min/max are parsed from the patient's resolved reference range —
    or from the saved Result snapshot when `item` is supplied;
    unit prefers the matched TestReferenceRange.unit, then test.unit.
    'display' is the unified reference-range string shown in the grid —
    a formatted 'min - max' for numeric ranges or the qualitative normal
    value (e.g. 'Negative', 'Nil') stored on test.normal_range.
    AdamLab stores 0/0 as "no range"; it is treated as empty here.
    'normal' is the raw normal_range text used for qualitative checks.
    """
    snap = _result_snapshot(item)
    text = (snap or {}).get('text') or ''
    if not text:
        text = resolve_range_for_order(test, order) or ''
    tlo, thi = parse_range_bounds(text)
    text_ok = (bool(text) and text.strip() not in ('—', '-', '–', '')
               and not (tlo == 0.0 and thi == 0.0))

    # Persisted snapshot bounds win; fall back to parsing the text.
    lo = (snap or {}).get('min')
    hi = (snap or {}).get('max')
    if lo is None:
        lo = tlo
    if hi is None:
        hi = thi
    if lo == 0.0 and hi == 0.0:
        lo = hi = None

    unit = ''
    patient = order_demographics(order) if order is not None else None
    if patient is not None:
        try:
            r = pick_range_for_patient(test, patient)
            if r is not None and getattr(r, 'unit', None):
                unit = r.unit
        except Exception:
            unit = ''
    if not unit:
        unit = getattr(test, 'unit', '') or ''

    normal = (getattr(test, 'normal_range', '') or '').strip()
    nlo, nhi = parse_range_bounds(normal)
    if nlo == 0.0 and nhi == 0.0:
        nlo = nhi = None
    if lo is None and hi is None:
        lo, hi = nlo, nhi

    if lo is not None and hi is not None:
        display = f'{lo:g} - {hi:g}'
    elif text_ok:
        display = text.strip()
    elif normal:
        display = normal
    else:
        display = ''

    return {'min': lo, 'max': hi, 'unit': unit, 'text': text,
            'display': display, 'normal': normal}

