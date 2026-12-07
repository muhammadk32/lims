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


# ---------------- CONFIG ----------------
PATIENT_GENDER_FIELD = 'gender'
PATIENT_AGE_FIELD    = 'age'              # integer age, preferred
PATIENT_DOB_FIELD    = 'date_of_birth'    # fallback if age is None
# ----------------------------------------


def _norm_gender(g):
    if not g:
        return 'any'
    g = str(g).strip().lower()
    if g in ('m', 'male'):
        return 'male'
    if g in ('f', 'female'):
        return 'female'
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
    if PATIENT_DOB_FIELD:
        dob = getattr(patient, PATIENT_DOB_FIELD, None)
        if not dob:
            return None
        if isinstance(dob, str):
            try:
                dob = date.fromisoformat(dob[:10])
            except ValueError:
                return None
        today = date.today()
        return today.year - dob.year - ((today.month, today.day) < (dob.month, dob.day))

    return None



def patient_age_days(patient):
    """Return patient age in days, preferring age_value/age_unit, then DOB."""
    if patient is None:
        return None
    v = getattr(patient, 'age_value', None)
    u = getattr(patient, 'age_unit', None)
    if v is not None and u:
        mult = {'days': 1, 'weeks': 7, 'months': 30, 'years': 365}.get(u)
        if mult:
            return int(v) * mult
    dob = getattr(patient, PATIENT_DOB_FIELD, None)
    if not dob:
        return None
    if isinstance(dob, str):
        try:
            dob = date.fromisoformat(dob[:10])
        except ValueError:
            return None
    return (date.today() - dob).days


def patient_gender(patient):
    if patient is None:
        return 'any'
    return _norm_gender(getattr(patient, PATIENT_GENDER_FIELD, None))


def _age_ok(rng, age):
    if rng.age_min_years is None and rng.age_max_years is None:
        return True
    if age is None:
        return False
    if rng.age_min_years is not None and age < rng.age_min_years:
        return False
    if rng.age_max_years is not None and age > rng.age_max_years:
        return False
    return True



def _days_ok(rng, days):
    if rng.age_min_days is None and rng.age_max_days is None:
        return False
    if days is None:
        return False
    if rng.age_min_days is not None and days < rng.age_min_days:
        return False
    if rng.age_max_days is not None and days > rng.age_max_days:
        return False
    return True

def pick_range(test, gender, age):
    """
    Priority (bounded beats unbounded, at every gender tier):
      1. exact gender + bounded age
      2. 'any'    gender + bounded age
      3. exact gender + unbounded
      4. 'any'    gender + unbounded
    """
    if test is None:
        return None
    g = _norm_gender(gender)
    rows = [r for r in getattr(test, 'reference_ranges', []) if r.is_active]
    if not rows:
        return None
    rows.sort(key=lambda r: (r.sort_order or 0, r.id or 0))

    def bounded(r):
        return r.age_min_years is not None or r.age_max_years is not None

    gender_order = [g] if g == 'any' else [g, 'any']

    # Pass 1: bounded-age ranges (exact gender first, then 'any')
    for want_gender in gender_order:
        for r in rows:
            if _norm_gender(r.gender) == want_gender and bounded(r) and _age_ok(r, age):
                return r

    # Pass 2: unbounded ranges (exact gender first, then 'any')
    for want_gender in gender_order:
        for r in rows:
            if _norm_gender(r.gender) == want_gender and not bounded(r):
                return r

    return None


def pick_range_for_patient(test, patient):
    """Day-aware wrapper: prefers day-based ranges when patient has DOB and is under 1y."""
    if test is None or patient is None:
        return None
    g = patient_gender(patient)
    years = patient_age_years(patient)
    days = patient_age_days(patient)

    rows = [r for r in getattr(test, 'reference_ranges', []) if r.is_active]
    if not rows:
        return None
    rows.sort(key=lambda r: (r.sort_order or 0, r.id or 0))

    def bounded_years(r):
        return r.age_min_years is not None or r.age_max_years is not None

    gender_order = [g] if g == 'any' else [g, 'any']

    # 1. day-based ranges (only if under 1y)
    if years is not None and years < 1 and days is not None:
        for want in gender_order:
            for r in rows:
                if _norm_gender(r.gender) == want and _days_ok(r, days):
                    return r

    # 2. year-based bounded
    for want in gender_order:
        for r in rows:
            if _norm_gender(r.gender) == want and bounded_years(r) and _age_ok(r, years):
                return r

    # 3. year-based unbounded
    for want in gender_order:
        for r in rows:
            if _norm_gender(r.gender) == want and not bounded_years(r):
                return r

    return None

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


def evaluate(test, value, gender, age):
    """
    Returns (flag, is_critical)
      flag        : 'normal' | 'abnormal' | 'unknown'
      is_critical : True if a critical threshold was crossed
    """
    v = _to_float(value)
    if v is None:
        return ('unknown', False)

    crit_txt = resolve_critical(test, gender, age)
    is_crit = False
    if crit_txt:
        for op, num in _CRIT_RE.findall(crit_txt):
            n = _to_float(num)
            if n is None:
                continue
            if op == '<'  and v <  n: is_crit = True
            if op == '<=' and v <= n: is_crit = True
            if op == '>'  and v >  n: is_crit = True
            if op == '>=' and v >= n: is_crit = True

    rng_txt = resolve_range_text(test, gender, age)
    if not rng_txt:
        return ('unknown', is_crit)

    m = _RANGE_RE.search(rng_txt)
    if not m:
        return ('unknown', is_crit)
    lo, hi = _to_float(m.group(1)), _to_float(m.group(2))
    if lo is None or hi is None:
        return ('unknown', is_crit)

    if lo <= v <= hi:
        return ('normal', is_crit)
    return ('abnormal', is_crit)


def evaluate_patient(test, value, patient):
    """Convenience: pass a Patient object directly."""
    return evaluate(test, value, patient_gender(patient), patient_age_years(patient))


# ===== Phase 3: consumer helpers =====
def resolve_range_for_order(test, order):
    """
    One-call helper for templates and PDF builders.
    Returns the range string for the order's patient.
    Falls back to test.normal_range if no matching reference range.
    Day-aware: prefers day-based ranges for patients under 1 year with a DOB.
    """
    if test is None:
        return ''
    if order is None:
        return getattr(test, 'normal_range', '') or ''
    patient = getattr(order, 'patient', None)
    r = pick_range_for_patient(test, patient)
    if r and r.range_text:
        return r.range_text
    # fallback: legacy gender+age lookup, then test.normal_range
    g = patient_gender(patient)
    a = patient_age_years(patient)
    return resolve_range_text(test, g, a)


def evaluate_for_order(test, value, order):
    """
    Same as evaluate(), but takes an order instead of (gender, age).
    Returns (flag, is_critical).
    """
    if test is None or order is None:
        return ('unknown', False)
    patient = getattr(order, 'patient', None)
    return evaluate(test, value, patient_gender(patient), patient_age_years(patient))


# ===== Phase 4: combined flag helpers =====
def flag_for_order(test, value, order):
    """Return 'normal' | 'abnormal' | 'unknown'."""
    flag, _ = evaluate_for_order(test, value, order)
    return flag


def critical_for_order(test, value, order):
    """Return True if the value crosses a critical threshold."""
    _, is_crit = evaluate_for_order(test, value, order)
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


def range_meta_for_order(test, order):
    """Return {'min','max','unit','text','display','normal'} for the entry grid.

    min/max are parsed from the patient's resolved reference range;
    unit prefers the matched TestReferenceRange.unit, then test.unit.
    'display' is the unified reference-range string shown in the grid —
    a formatted 'min - max' for numeric ranges or the qualitative normal
    value (e.g. 'Negative', 'Nil') stored on test.normal_range.
    AdamLab stores 0/0 as "no range"; it is treated as empty here.
    'normal' is the raw normal_range text used for qualitative checks.
    """
    text = resolve_range_for_order(test, order) or ''
    tlo, thi = parse_range_bounds(text)
    text_ok = (bool(text) and text.strip() not in ('—', '-', '–', '')
               and not (tlo == 0.0 and thi == 0.0))
    lo, hi = tlo, thi
    if lo == 0.0 and hi == 0.0:
        lo = hi = None

    unit = ''
    patient = getattr(order, 'patient', None) if order is not None else None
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

