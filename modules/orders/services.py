"""Business logic for order creation, payment, status, approval.

No HTTP, no flash, no redirect. Pure domain operations.
"""
from datetime import datetime

from extensions import db
from core.audit import log_action, log_test_activity
from modules.referrals.services import upsert_referral
from .models import Order, OrderItem, OrderStatus
from .queries import (
    generate_order_code,
    generate_patient_code,
    parse_date,
    round_money,
)


# ============================================================
# New order (the big POST)
# ============================================================
def _item_extras(form, test_id):
    """Pull per-item snapshot fields from the form."""
    from datetime import datetime as _dt
    try:
        rpt = form.get(f'reporting_date_{test_id}', '').strip()
        rpt_dt = _dt.strptime(rpt.replace('T', ' ')[:16], '%Y-%m-%d %H:%M') if rpt else None
    except (ValueError, TypeError):
        rpt_dt = None
    return {
        'reporting_date': rpt_dt,
        'sample_type': (form.get(f'sample_type_{test_id}', '') or '').strip() or None,
    }


def _company_rate(form, test_id, fallback_price):
    raw = form.get(f'company_rate_{test_id}', '').strip()
    if raw:
        try:
            return float(raw)
        except (ValueError, TypeError):
            pass
    return fallback_price


def _is_parameter_marker(test):
    """True for '**'-prefixed names or 'heading'-format tests —
    section markers that are never billable."""
    return bool(test) and (
        (test.name or '').strip().startswith('**')
        or getattr(test, 'is_heading', False)
    )


def create_patient(form):
    """Build + persist a new Patient from the reception form.

    Returns the Patient instance (already flushed, has .id).
    Raises ValueError with a user-facing message on validation failure.
    """
    from modules.patients.models import Patient

    age_value, age_unit = _parse_age(form)

    full_name = (
        form.get('patient_name')
        or form.get('full_name')
        or ''
    ).strip()
    if not full_name:
        raise ValueError('Patient name is required.')

    age_val = form.get('age', type=float)
    if not age_val:
        v = form.get('age_value', type=float) or 0
        unit = (form.get('age_unit') or 'years').strip()
        if not v:
            years = form.get('age_years', type=int) or 0
            months = form.get('age_months', type=int) or 0
            days = form.get('age_days', type=int) or 0
            if years or months or days:
                age_val = years + round((months * 30 + days) / 365.0, 2)
        else:
            if unit == 'years':
                age_val = v
            elif unit == 'months':
                age_val = v / 12.0
            elif unit == 'days':
                age_val = v / 365.0

    patient = Patient(
        patient_code=generate_patient_code(),
        full_name=full_name,
        age=int(round(age_val)) if age_val else None,
        age_value=age_value,
        age_unit=age_unit,
        date_of_birth=parse_date(form.get('date_of_birth')),
        gender=(form.get('gender') or form.get('patient_gender') or '').strip() or None,
        phone=(form.get('phone') or form.get('patient_phone') or '').strip() or None,
        email=(form.get('email') or form.get('patient_email') or '').strip() or None,
        address=(form.get('address') or form.get('patient_address') or '').strip() or None,
        blood_group=(form.get('blood_group') or form.get('patient_blood_group') or '').strip() or None,
        mrn=(form.get('mrn') or '').strip() or None,
        notes=None,
    )
    db.session.add(patient)
    db.session.flush()
    log_action(
        'create', 'patient', patient.id,
        f'Created patient {patient.full_name} ({patient.patient_code}) via reception',
    )
    return patient


def create_order(patient, tests, form, user):
    """Build + persist an Order with items, discount, and optional payment.

    Returns the Order instance (committed).
    Raises ValueError with a user-facing message on validation failure.
    """
    from modules.billing.models import Payment, PaymentMethod

    if not tests:
        raise ValueError('Please select at least one test.')

    # ---------- Laboratory / Company ----------
    company_id_raw = form.get('company_id') or ''
    company_name = (form.get('company_name') or '').strip() or None
    try:
        company_id = int(company_id_raw) if company_id_raw else None
    except (ValueError, TypeError):
        company_id = None

    # ---------- Referral ----------
    # The form field can hold either:
    #   - a numeric User id (registered doctor)
    #   - a free-text name (external / walk-in referral)
    referred_by = (form.get('referred_by') or '').strip() or None
    doctor_id = None
    referred_by_name = None
    if referred_by:
        try:
            doctor_id = int(referred_by)
        except (ValueError, TypeError):
            referred_by_name = referred_by

    # ---------- Sample date ----------
    # The form's datetime-local value is Asia/Karachi wall time — convert
    # to naive UTC for storage (display layer adds PKT back).
    from core.helpers import local_input_to_utc
    sample_date_str = form.get('sample_date') or ''
    sample_collected_at = local_input_to_utc(sample_date_str)
    if not sample_collected_at:
        sample_collected_at = datetime.utcnow()

    # ---------- Create order ----------
    order = Order(
        order_code=generate_order_code(),
        patient_id=patient.id,
        doctor_id=doctor_id,
        status=OrderStatus.PENDING,
        sample_collected_at=sample_collected_at,
        notes=(form.get('notes') or '').strip() or None,
        referred_by_name=referred_by_name,
        company_id=company_id,
        company_name=company_name,
        created_by_id=user.id,
        dues_received=0.0,
    )

    db.session.add(order)
    db.session.flush()

    # Freeze patient demographics onto this order — later edits to the
    # shared Patient record must not rewrite this order's history.
    order.snapshot_patient(patient)

    # ---------- Items ----------
    # ---- Safety: reject any inactive test (defense-in-depth) ----
    _inactive = [t for t in tests if not getattr(t, 'is_active', True)]
    if _inactive:
        names = ', '.join(t.name for t in _inactive[:3])
        extra = ' …' if len(_inactive) > 3 else ''
        raise ValueError(f'Cannot create order. These tests are inactive: {names}{extra}')

    # ---- '**' parameter/section markers are never billable line items ----
    tests = [t for t in tests if not _is_parameter_marker(t)]
    if not tests:
        raise ValueError('Please select at least one test.')

    # ---- B3 guard: block any test (panel or standalone) that is already inside a selected package ----
    selected_ids = {t.id for t in tests}
    conflicts = []
    for panel in [t for t in tests if t.is_panel]:
        for param in panel.get_parameters():
            if param.id in selected_ids and param.id != panel.id:
                conflicts.append((panel.name, param.name))
    if conflicts:
        lines = ['<b>Cannot create order.</b> These tests are already included in a selected package:']
        for pkg, tst in conflicts:
            lines.append(f'<br>&bull; <b>{tst}</b> is inside <b>{pkg}</b>')
        lines.append('<br>Please remove the duplicate tests and try again.')
        raise ValueError(' '.join(lines))

    for t in tests:
        extras = _item_extras(form, t.id)
        comp_rate = _company_rate(form, t.id, t.price)
        if t.is_panel:
            parent = OrderItem(
                order_id=order.id,
                test_id=t.id,
                price=t.price,
                company_rate=comp_rate,
                parent_item_id=None,
                sort_order=0,
                **extras,
            )
            db.session.add(parent)
            db.session.flush()
            for idx, param in enumerate(t.get_parameters()):
                db.session.add(OrderItem(
                    order_id=order.id,
                    test_id=param.id,
                    price=0.0,
                    parent_item_id=parent.id,
                    sort_order=idx,
                ))
        else:
            db.session.add(OrderItem(
                order_id=order.id,
                test_id=t.id,
                price=t.price,
                company_rate=comp_rate,
                parent_item_id=None,
                sort_order=0,
                **extras,
            ))

    db.session.flush()

    # ---------- Discount ----------
    discount_type = (form.get('discount_type') or 'amount').strip()
    if discount_type not in ('amount', 'percent'):
        discount_type = 'amount'

    order.discount_type = discount_type
    order.discount_reason = (form.get('discount_reason') or '').strip() or None

    if discount_type == 'percent':
        try:
            pct = max(0.0, min(100.0, float(form.get('discount_percent') or 0)))
        except (ValueError, TypeError):
            pct = 0.0
        order.discount_percent = pct
        order.discount_amount = 0.0
    else:
        try:
            amt = max(0.0, float(form.get('discount_amount') or 0))
        except (ValueError, TypeError):
            amt = 0.0
        order.discount_amount = round_money(amt)
        order.discount_percent = 0.0

    # NEW: per-item discounts (respects outsourced caps)
    from modules.orders.discounts import apply_discounts
    apply_discounts(order)

    # NEW: rate-category override — apply BEFORE order-level discount recompute
    from modules.orders.rate_resolver import resolve_rate_for_order
    _rate_pct, _comm_pct = resolve_rate_for_order(order)
    if _rate_pct > 0:
        for it in order.top_level_items:
            base = float(it.price or 0.0)
            disc = round(base * (_rate_pct / 100.0), 2)
            it.applied_discount_pct = _rate_pct
            it.applied_discount_amount = disc
            it.discount_source = 'rate_category'

    # Persist the effective post-cap discount amount so the order row
    # reflects the real discount even in percent mode.
    order.discount_amount = order.discount_value

    order.recompute_total()

    # Guard: flag when 100 percent discount wipes the entire total
    _warn_full_discount = (order.subtotal > 0 and order.final_total <= 0.01)


    # ---------- Payment ----------
    try:
        pay_amount = float(form.get('payment_amount') or 0)
    except (ValueError, TypeError):
        pay_amount = 0.0
    pay_amount = round_money(pay_amount)

    if pay_amount > 0.001:
        method = (form.get('payment_method') or PaymentMethod.CASH).strip()
        if method not in PaymentMethod.CHOICES:
            method = PaymentMethod.CASH

        pay_amount = min(pay_amount, order.final_total)
        db.session.add(Payment(
            order_id=order.id,
            amount=pay_amount,
            method=method,
            reference=(form.get('payment_reference') or '').strip() or None,
            notes=None,
            received_by_id=user.id,
        ))
        db.session.flush()
        order.paid = order.is_fully_paid

    # ---------- Commission (percent of final total) ----------
    if referred_by_name:
        try:
            from modules.referrals.models import Referral as _Ref
            _ref = _Ref.query.filter(_Ref.name.ilike(referred_by_name)).first()
            if _ref and (_ref.commission_percent or 0) > 0:
                # Commission = (Subtotal x %) - Discount   (floor at 0)
                _pct = _ref.commission_percent or 0
                _sub = order.subtotal or 0
                _disc = order.discount_value or 0
                _amt = (_sub * (_pct / 100.0)) - _disc
                order.commission_amount = round(max(0.0, _amt), 2)
        except Exception as _e:
            print(f'[orders.services] commission calc failed: {_e}')

    # ---------- Rate-category commission override ----------
    if _comm_pct > 0:
        order.commission_amount = round(
            (order.subtotal or 0) * (_comm_pct / 100.0), 2)

    # ---------- Referral suggestion cache ----------
    # Store the free-text name in the suggestions table for the typeahead.
    if referred_by_name:
        try:
            upsert_referral(referred_by_name)
        except Exception as e:
            print(f'[orders.services] referral upsert failed: {e}')

    # Per-test activity log — registration puts every test at
    # 'Sample To Come' on its audit trail.
    for _it in order.top_level_items:
        log_test_activity(_it, 'Sample To Come', user=user)

    db.session.commit()

    log_action(
        'create', 'order', order.id,
        f'Created order {order.order_code} for {patient.full_name} — '
        f'subtotal {order.subtotal:.2f}, discount {order.discount_value:.2f}, '
        f'total {order.final_total:.2f}',
    )
    # Flash a warning if the discount wiped the full amount
    if _warn_full_discount:
        try:
            from flask import flash
            flash(
                'Note: order ' + order.order_code +
                ' has a 100 percent discount - Rs 0 is due from the patient.',
                'warning',
            )
        except Exception:
            pass

    return order


# ============================================================
# Status / payment / cancel
# ============================================================
def change_order_status(order, new_status, user):
    """Update status. Returns True on success, False if invalid."""
    if new_status not in OrderStatus.CHOICES:
        return False
    old_status = order.status
    order.status = new_status
    # Transitioning INTO collected stamps the real collection time —
    # overwrites the registration-time value.
    if (new_status == OrderStatus.COLLECTED
            and old_status != OrderStatus.COLLECTED):
        order.sample_collected_at = datetime.utcnow()
    db.session.commit()
    log_action('status', 'order', order.id,
               f'Order {order.order_code} â†’ {new_status}')
    return True


def set_paid(order, value, user):
    """Toggle the legacy paid flag."""
    order.paid = bool(value)
    db.session.commit()
    if value:
        log_action('payment', 'order', order.id,
                   f'Marked {order.order_code} paid (legacy flag)')
    return order


def cancel_order(order, reason, user):
    """Cancel an order and automatically refund any amount already paid.

    Creates a negative Payment row so the refund is deducted from the
    Cash Summary on the date of cancellation.

    Returns (ok, error_message, refund_amount).
    """
    from modules.billing.models import Payment, PaymentMethod
    from modules.orders.models import OrderStatus

    if order.status == OrderStatus.CANCELLED:
        return False, 'Order is already cancelled.', 0.0

    reason = (reason or '').strip()
    if not reason:
        return False, 'Please provide a reason for cancellation.', 0.0

    now = datetime.utcnow()
    refund_amount = round_money(order.paid_amount or 0)

    # 1. Cancel the order
    order.status = OrderStatus.CANCELLED
    order.cancel_reason = reason
    order.cancelled_at = now
    order.cancelled_by_id = user.id if user else None

    # 2. Auto-refund whatever was paid
    if refund_amount > 0.001:
        db.session.add(Payment(
            order_id=order.id,
            amount=-refund_amount,               # negative = refund
            method=PaymentMethod.CASH,
            reference='Auto-refund on cancellation',
            notes=f'Cancelled: {reason[:120]}',
            received_by_id=user.id if user else None,
        ))
        order.refunded_at = now

    db.session.commit()

    log_action(
        'cancel', 'order', order.id,
        f'Cancelled order {order.order_code} — refunded Rs {refund_amount:.2f} '
        f'({reason[:80]})',
    )
    return True, None, refund_amount


def approve_order(order, user):
    """Approve a completed/correction order. Returns (ok, error_message)."""
    if order.status not in (OrderStatus.COMPLETED, OrderStatus.CORRECTION):
        return False, 'Only completed or correction orders can be approved.'
    if not order.all_results_done:
        return False, 'Cannot approve — some results are still missing.'

    order.status = OrderStatus.APPROVED
    order.reported_at = datetime.utcnow()
    order.reported_by_id = user.id
    order.correction_note = None

    # Consume any Daily Ledger action / workflow flags — approved tests
    # leave the lab worklists and their badges return to normal.
    for it in order.items:
        if it.status in ITEM_ACTIONS or it.status == 'result_entry':
            it.status = 'pending'
            it.is_delayed = False

    for it in order.top_level_items:
        log_test_activity(it, 'Approved Report', user=user)

    db.session.commit()

    log_action('approve', 'order', order.id,
               f'Approved report {order.order_code}')
    return True, None


def send_back_order(order, reason, user):
    """Send a completed/approved order back for correction.
    Returns (ok, error_message)."""
    if order.status not in (OrderStatus.COMPLETED, OrderStatus.APPROVED):
        return False, 'Only completed or approved orders can be sent back.'
    if not reason:
        return False, 'Please provide a reason for sending back.'

    order.status = OrderStatus.CORRECTION
    order.correction_note = reason
    order.correction_at = datetime.utcnow()
    order.correction_by_id = user.id
    order.reported_at = None
    order.reported_by_id = None
    db.session.commit()

    log_action('correction', 'order', order.id,
               f'Sent back {order.order_code} for correction: {reason[:80]}')
    return True, None

# ============================================================
# Edit / unlock / un-cancel
# ============================================================
def update_order(order, form, keep_item_ids, new_test_ids, user):
    """Update an order's patient info, tests, discount and referral.

    keep_item_ids : OrderItem.id values for existing top-level rows to keep.
    new_test_ids  : Test.id values for tests being added (Test ids ONLY —
                    never OrderItem ids; mixing the two namespaces is what
                    used to spawn phantom billable rows).

    Blocks when results exist unless the order has been unlocked by admin.
    Removing a test is blocked when that test already has a result.

    Returns (ok, error_message).
    """
    from modules.orders.models import OrderStatus, OrderItem
    from modules.patients.models import Patient
    from modules.tests.models import Test

    if order.status == OrderStatus.CANCELLED:
        return False, 'Cancelled orders cannot be edited.'
    if order.has_any_results and not order.edit_unlocked:
        return False, 'Results already entered. An admin must unlock the order first.'

    # ---- 1. Update patient snapshot (per-order only) ----
    # Writes go to the order's own snapshot columns — never to the shared
    # Patient record — so editing one order cannot change other orders.
    name = (form.get('patient_name') or '').strip()
    if name:
        order.patient_name = name
    for field, col in (
        ('phone', 'patient_phone'),
        ('email', 'patient_email'),
        ('address', 'patient_address'),
        ('gender', 'patient_gender'),
        ('blood_group', 'patient_blood_group'),
    ):
        v = (form.get(f'patient_{field}') or form.get(field) or '').strip()
        if v or v == '':
            setattr(order, col, v or None)
    try:
        age = form.get('patient_age', type=int)
        if age is not None:
            order.patient_age = age or None
            order.patient_dob = None  # explicit age wins over stored DOB
    except Exception:
        pass

    # ---- 2. Update items ----
    current_top = list(order.top_level_items)
    keep_ids = set(keep_item_ids or [])
    kept = [i for i in current_top if i.id in keep_ids]

    # Resolve the tests the user wants to add BEFORE mutating anything,
    # so a conflict aborts cleanly.
    existing_test_ids = {i.test_id for i in kept}
    covered_ids = set(existing_test_ids)
    for i in kept:
        for c in i.children:
            covered_ids.add(c.test_id)

    new_tests = []
    added_test_ids = set()
    conflicts = []
    for tid in new_test_ids or []:
        if tid in existing_test_ids or tid in added_test_ids:
            continue
        t = Test.query.get(tid)
        if not t or not getattr(t, 'is_active', True):
            continue
        if _is_parameter_marker(t):
            continue
        if tid in covered_ids:
            owner = next((i.test.name for i in kept
                          if any(c.test_id == tid for c in i.children)), None)
            conflicts.append((t.name, owner or 'this order'))
            continue
        new_tests.append(t)
        added_test_ids.add(t.id)

    if conflicts:
        lines = ['<b>Cannot update order.</b> These tests are already included in a selected package:']
        for tst, pkg in conflicts:
            lines.append(f'<br>&bull; <b>{tst}</b> is inside <b>{pkg}</b>')
        lines.append('<br>Please remove the duplicate tests and try again.')
        return False, ' '.join(lines)

    # Remove top-level items whose id is not kept
    for item in current_top:
        if item.id not in keep_ids:
            # block if it has a result (or any child has a result)
            has_result = bool((item.result_value or '').strip())
            if not has_result and item.has_children:
                has_result = any((c.result_value or '').strip() for c in item.children)
            if has_result:
                return False, f'Cannot remove "{item.test.name if item.test else item.id}" — it already has a result.'
            db.session.delete(item)

    db.session.flush()

    # Add the new tests — identical records to create_order
    for t in new_tests:
        extras = _item_extras(form, t.id)
        comp_rate = _company_rate(form, t.id, t.price)
        if t.is_panel:
            parent = OrderItem(order_id=order.id, test_id=t.id, price=t.price,
                               company_rate=comp_rate,
                               parent_item_id=None, sort_order=0, **extras)
            db.session.add(parent)
            db.session.flush()
            for idx, param in enumerate(t.get_parameters()):
                db.session.add(OrderItem(order_id=order.id, test_id=param.id, price=0.0,
                                         parent_item_id=parent.id, sort_order=idx))
        else:
            db.session.add(OrderItem(order_id=order.id, test_id=t.id, price=t.price,
                                     company_rate=comp_rate,
                                     parent_item_id=None, sort_order=0, **extras))
    db.session.flush()

    # New work on a finished order sends it back into the lab pipeline so
    # the added tests surface on the Result Entry queue.
    if new_tests and order.status in (OrderStatus.COMPLETED, OrderStatus.APPROVED):
        was_approved = order.status == OrderStatus.APPROVED
        order.status = OrderStatus.IN_PROCESS
        order.reported_at = None
        order.reported_by_id = None
        if was_approved:
            for it in order.top_level_items:
                it.verified_at = None
                it.verified_by_id = None

    # ---- 3. Discount ----
    dtype = (form.get('discount_type') or 'amount').strip()
    if dtype not in ('amount', 'percent'):
        dtype = 'amount'
    order.discount_type = dtype
    order.discount_reason = (form.get('discount_reason') or '').strip() or None
    if dtype == 'percent':
        try:
            order.discount_percent = max(0.0, min(100.0, float(form.get('discount_percent') or 0)))
            order.discount_amount = 0.0
        except (ValueError, TypeError):
            order.discount_percent = 0.0
    else:
        try:
            order.discount_amount = round_money(float(form.get('discount_amount') or 0))
            order.discount_percent = 0.0
        except (ValueError, TypeError):
            order.discount_amount = 0.0

    # NEW: per-item discounts (respects outsourced caps)
    from modules.orders.discounts import apply_discounts
    apply_discounts(order)

    # NEW: rate-category override — apply BEFORE order-level discount recompute
    from modules.orders.rate_resolver import resolve_rate_for_order
    _rate_pct, _comm_pct = resolve_rate_for_order(order)
    if _rate_pct > 0:
        for it in order.top_level_items:
            base = float(it.price or 0.0)
            disc = round(base * (_rate_pct / 100.0), 2)
            it.applied_discount_pct = _rate_pct
            it.applied_discount_amount = disc
            it.discount_source = 'rate_category'

    # Persist the effective post-cap discount amount so the order row
    # reflects the real discount even in percent mode.
    order.discount_amount = order.discount_value

    order.recompute_total()

    # ---- 4. Referral ----
    ref_name = (form.get('referred_by') or '').strip() or None
    if ref_name is not None:
        try:
            order.doctor_id = int(ref_name)
            order.referred_by_name = None
        except (ValueError, TypeError):
            order.doctor_id = None
            order.referred_by_name = ref_name
            try:
                upsert_referral(ref_name)
            except Exception:
                pass

    # ---- 5. Lock again if admin had unlocked and no results now exist ----
    if order.edit_unlocked and not order.has_any_results:
        order.edit_unlocked = False
        order.edit_unlocked_at = None
        order.edit_unlocked_by_id = None

    db.session.commit()
    log_action('update', 'order', order.id,
               f'Edited order {order.order_code}')
    return True, None


def update_order_full(order, form, test_ids, user):
    """Full registration-form edit: patient snapshot, tests basket diff,
    order metadata (referral / laboratory / registration date), billing
    discount, and payment delta.

    test_ids are Test.id values for EVERY row in the basket (kept + new) —
    diffing is done by test_id against the order's existing top-level items,
    so OrderItem.id / Test.id namespaces can never collide.

    Items that already have results cannot be removed (same rule as
    update_order). Newly added tests get identical records to create_order
    (company_rate, reporting_date, sample_type, panel children, 'pending'
    item status) and '**' parameter markers are never added.

    Returns (ok, error_message).
    """
    from modules.orders.models import OrderStatus, OrderItem
    from modules.billing.models import Payment, PaymentMethod
    from modules.tests.models import Test

    if order.status == OrderStatus.CANCELLED:
        return False, 'Cancelled orders cannot be edited.'
    if order.has_any_results and not order.edit_unlocked:
        return False, 'Results already entered. An admin must unlock the order first.'

    # ---------- 1. Patient snapshot (per-order columns) ----------
    name = (form.get('patient_name') or form.get('full_name') or '').strip()
    if name:
        order.patient_name = name
    for field, col in (
        ('phone', 'patient_phone'),
        ('patient_phone', 'patient_phone'),
        ('email', 'patient_email'),
        ('patient_email', 'patient_email'),
        ('address', 'patient_address'),
        ('patient_address', 'patient_address'),
        ('gender', 'patient_gender'),
        ('patient_gender', 'patient_gender'),
        ('blood_group', 'patient_blood_group'),
        ('patient_blood_group', 'patient_blood_group'),
    ):
        # Skip fields not rendered by the current form config —
        # otherwise hidden fields would wipe stored values.
        if field not in form:
            continue
        v = (form.get(field) or '').strip()
        setattr(order, col, v or None)

    if 'age_value' in form or 'age' in form or 'age_years' in form:
        age_value, age_unit = _parse_age(form)
        order.patient_age_value = age_value
        order.patient_age_unit = age_unit
        order.patient_age = (int(round(_to_years(age_value, age_unit)))
                             if age_value is not None else None)
    dob = parse_date(form.get('date_of_birth') or form.get('patient_dob'))
    if dob is not None:
        order.patient_dob = dob

    # MRN has no order-snapshot column — it lives on the shared Patient.
    patient = order.patient
    if patient is not None:
        mrn = (form.get('mrn') or form.get('patient_mr_no') or '').strip()
        if mrn:
            patient.mrn = mrn

    # ---------- 2. Tests basket — diff by Test.id ----------
    incoming_ids = set(test_ids or [])
    current_top = list(order.top_level_items)

    # Resolve incoming tests once (keep inactive ones so kept rows survive)
    all_incoming = {}
    if incoming_ids:
        for t in Test.query.filter(Test.id.in_(incoming_ids)).all():
            all_incoming[t.id] = t

    # Kept = existing top-level items whose test is still in the basket.
    # '**' parameter markers are never valid basket rows — they get dropped.
    def _is_kept(item):
        t = item.test
        return (t is not None and item.test_id in incoming_ids
                and not _is_parameter_marker(t))

    kept = [i for i in current_top if _is_kept(i)]
    kept_test_ids = {i.test_id for i in kept}

    # Tests already covered inside kept panels can't be added standalone
    # (same guard as create_order / update_order).
    covered_ids = set(kept_test_ids)
    for i in kept:
        for c in i.children:
            covered_ids.add(c.test_id)

    to_add = []
    conflicts = []
    for tid in incoming_ids:
        if tid in kept_test_ids:
            continue
        t = all_incoming.get(tid)
        if t is None or not getattr(t, 'is_active', True) or _is_parameter_marker(t):
            continue
        if tid in covered_ids:
            owner = next((i.test.name for i in kept
                          if any(c.test_id == tid for c in i.children)), None)
            conflicts.append((t.name, owner or 'this order'))
            continue
        to_add.append(t)

    if conflicts:
        lines = ['<b>Cannot update order.</b> These tests are already included in a selected package:']
        for tst, pkg in conflicts:
            lines.append(f'<br>&bull; <b>{tst}</b> is inside <b>{pkg}</b>')
        lines.append('<br>Please remove the duplicate tests and try again.')
        return False, ' '.join(lines)

    # Remove top-level items no longer in the basket (blocked when results exist)
    for item in current_top:
        if _is_kept(item):
            continue
        if item.has_result:
            return False, (f'Cannot remove "{item.test.name if item.test else item.id}" '
                           f'— it already has a result.')
        db.session.delete(item)

    db.session.flush()

    # Refresh per-item snapshot fields on kept rows from the submitted
    # per-test inputs (reporting_date_{tid}, sample_type_{tid}, company_rate_{tid})
    for item in kept:
        tid = item.test_id
        rpt = (form.get(f'reporting_date_{tid}') or '').strip()
        if rpt:
            try:
                item.reporting_date = datetime.strptime(
                    rpt.replace('T', ' ')[:16], '%Y-%m-%d %H:%M')
            except (ValueError, TypeError):
                pass
        st = (form.get(f'sample_type_{tid}') or '').strip()
        if st:
            item.sample_type = st
        cr = (form.get(f'company_rate_{tid}') or '').strip()
        if cr:
            try:
                item.company_rate = float(cr)
            except (ValueError, TypeError):
                pass

    # Add new tests — identical records to create_order
    for t in to_add:
        extras = _item_extras(form, t.id)
        comp_rate = _company_rate(form, t.id, t.price)
        if t.is_panel:
            parent = OrderItem(order_id=order.id, test_id=t.id, price=t.price,
                               company_rate=comp_rate,
                               parent_item_id=None, sort_order=0, **extras)
            db.session.add(parent)
            db.session.flush()
            for idx, param in enumerate(t.get_parameters()):
                db.session.add(OrderItem(order_id=order.id, test_id=param.id, price=0.0,
                                         parent_item_id=parent.id, sort_order=idx))
        else:
            db.session.add(OrderItem(order_id=order.id, test_id=t.id, price=t.price,
                                     company_rate=comp_rate,
                                     parent_item_id=None, sort_order=0, **extras))
    db.session.flush()
    # Drop deleted items from the loaded collection so later
    # top_level_items / recompute_total see post-delete state.
    db.session.expire(order, ['items'])

    # ---------- 3. Order metadata ----------
    ref = (form.get('referred_by') or '').strip()
    if ref:
        try:
            order.doctor_id = int(ref)
            order.referred_by_name = None
        except (ValueError, TypeError):
            order.doctor_id = None
            order.referred_by_name = ref
            try:
                upsert_referral(ref)
            except Exception:
                pass
    elif 'referred_by' in form:
        order.doctor_id = None
        order.referred_by_name = None

    company_id_raw = form.get('company_id') or ''
    try:
        order.company_id = int(company_id_raw) if company_id_raw else None
    except (ValueError, TypeError):
        order.company_id = None
    order.company_name = (form.get('company_name') or '').strip() or None

    sample_date_str = form.get('sample_date') or ''
    if sample_date_str:
        from core.helpers import local_input_to_utc
        parsed = local_input_to_utc(sample_date_str)
        if parsed:
            order.sample_collected_at = parsed
    if 'notes' in form:
        order.notes = (form.get('notes') or '').strip() or None

    # ---------- 4. Discount (same rules as create_order / update_order) ----------
    dtype = (form.get('discount_type') or 'amount').strip()
    if dtype not in ('amount', 'percent'):
        dtype = 'amount'
    order.discount_type = dtype
    order.discount_reason = (form.get('discount_reason') or '').strip() or None
    if dtype == 'percent':
        try:
            order.discount_percent = max(0.0, min(100.0, float(form.get('discount_percent') or 0)))
            order.discount_amount = 0.0
        except (ValueError, TypeError):
            order.discount_percent = 0.0
    else:
        try:
            order.discount_amount = round_money(float(form.get('discount_amount') or 0))
            order.discount_percent = 0.0
        except (ValueError, TypeError):
            order.discount_amount = 0.0

    from modules.orders.discounts import apply_discounts
    apply_discounts(order)

    from modules.orders.rate_resolver import resolve_rate_for_order
    _rate_pct, _comm_pct = resolve_rate_for_order(order)
    if _rate_pct > 0:
        for it in order.top_level_items:
            base = float(it.price or 0.0)
            disc = round(base * (_rate_pct / 100.0), 2)
            it.applied_discount_pct = _rate_pct
            it.applied_discount_amount = disc
            it.discount_source = 'rate_category'

    # Persist the effective post-cap discount amount so the order row
    # reflects the real discount even in percent mode.
    order.discount_amount = order.discount_value

    order.recompute_total()

    # ---------- 5. Payment — payment_amount is the cumulative received
    # target; only the delta over what's already recorded becomes a
    # new Payment row (prevents double-counting on re-save). ----------
    try:
        pay_target = round_money(float(form.get('payment_amount') or 0))
    except (ValueError, TypeError):
        pay_target = 0.0
    extra = round_money(pay_target - (order.paid_amount or 0.0))
    if extra > 0.001:
        method = (form.get('payment_method') or PaymentMethod.CASH).strip()
        if method not in PaymentMethod.CHOICES:
            method = PaymentMethod.CASH
        db.session.add(Payment(
            order_id=order.id,
            amount=extra,
            method=method,
            reference=(form.get('payment_reference') or '').strip() or None,
            notes='Recorded via order edit',
            received_by_id=user.id if user else None,
        ))
        order.paid = order.is_fully_paid

    # ---------- 6. Status — new work needs a fresh sample, so the order
    # re-enters at PENDING ("Sample To Come") and walks the standard
    # collection → received → in-process pipeline again. Item-level
    # status stays 'pending', exactly like /orders/new registration. ----------
    if to_add and order.status != OrderStatus.PENDING:
        order.status = OrderStatus.PENDING
        order.reported_at = None
        order.reported_by_id = None

    # ---------- 7. Lock again if admin had unlocked and no results now exist ----------
    if order.edit_unlocked and not order.has_any_results:
        order.edit_unlocked = False
        order.edit_unlocked_at = None
        order.edit_unlocked_by_id = None

    db.session.commit()
    log_action('update', 'order', order.id,
               f'Edited order {order.order_code} (full form)')
    return True, None


def unlock_order(order, user):
    """Admin unlocks editing of an order with existing results."""
    if not order.has_any_results:
        return False, 'No results exist — order is already editable.'
    order.edit_unlocked = True
    order.edit_unlocked_at = datetime.utcnow()
    order.edit_unlocked_by_id = user.id
    db.session.commit()
    log_action('unlock', 'order', order.id,
               f'Unlocked {order.order_code} for editing (results exist)')
    return True, None


def lock_order(order, user):
    order.edit_unlocked = False
    order.edit_unlocked_at = None
    order.edit_unlocked_by_id = None
    db.session.commit()
    log_action('lock', 'order', order.id,
               f'Locked {order.order_code} again')
    return True, None


def un_cancel_order(order, user):
    """Admin reverses a cancellation and reverses the refund if any was made.

    Reverses the auto-refund by creating a compensating positive Payment.
    Returns (ok, error_message, restored_amount).
    """
    from modules.orders.models import OrderStatus
    from modules.billing.models import Payment, PaymentMethod

    if order.status != OrderStatus.CANCELLED:
        return False, 'Order is not cancelled.', 0.0

    # Find the auto-refund payment (if any) — negative amount
    refund_payments = [p for p in order.payments if (p.amount or 0) < -0.001]
    refund_total = sum(abs(p.amount) for p in refund_payments)

    now = datetime.utcnow()

    if refund_total > 0.001:
        # Compensating positive payment to reverse the refund
        db.session.add(Payment(
            order_id=order.id,
            amount=refund_total,
            method=PaymentMethod.CASH,
            reference='Reversal of refund (un-cancel)',
            notes=f'Reversing refund due to un-cancel by {user.username if user else "admin"}',
            received_by_id=user.id if user else None,
        ))

    order.status = OrderStatus.COMPLETED
    order.cancel_reason = None
    order.cancelled_at = None
    order.cancelled_by_id = None
    order.refunded_at = None

    db.session.commit()
    log_action('un_cancel', 'order', order.id,
               f'Un-cancelled {order.order_code} — reversed refund {refund_total:.2f}')
    return True, None, refund_total


# ============================================================
# Per-test action + comment (Daily Ledger expandable rows)
# ============================================================
ITEM_ACTIONS = {
    'in_process':        'Test In Process',
    'sample_to_come':    'Sample To Come',
    'test_delayed':      'Test Delayed',
    'problem_in_sample': 'Problem in Sample',
    'sample_repeat':     'Sample Repeat',
    'patient_refused':   'Patient Refused',
}

# Stay-in-place actions — a test with one of these statuses is held OUT
# of every lab worklist (receiving / in-process / results / verification)
# until it is explicitly moved back via Sample To Come or Test In Process.
HOLD_ACTIONS = {'test_delayed', 'problem_in_sample',
                'sample_repeat', 'patient_refused'}

# Internal stage: sample received, waiting for the TEST IN PROCESS step.
# Set by mark_received on Daily-Ledger recollection items so they surface
# on /lab/in-process and can NEVER skip straight to results entry.
RECEIVED_STAGE = 'received'

# Statuses excluded from results entry / verification: holds plus tests
# that were received but not yet started.
RESULTS_EXCLUDED = HOLD_ACTIONS | {RECEIVED_STAGE}


def update_item_action(item, action, comment, user, action_touched=True):
    """Persist the reception/lab action + comment for one OrderItem.

    `action` must be a key of ITEM_ACTIONS or '' (resets to 'pending').
    `comment` is stored on item.action_note (free text, never touches
    result_notes / correction_note so reports and correction flow are
    unaffected).

    `action_touched=False` means the user only edited the comment —
    the item's current status/routing flags are left untouched and the
    activity log records a 'Comment Updated' entry instead.

    Returns (ok, error_message).
    """
    order = item.order
    if not order:
        return False, 'Item does not belong to any order.'
    if order.status == OrderStatus.CANCELLED:
        return False, 'Cannot update tests on a cancelled order.'

    action = (action or '').strip()
    comment = (comment or '').strip()

    if not action_touched:
        # Comment-only update — preserve whatever stage the test is in.
        item.action_note = comment or None
        log_test_activity(item, 'Comment Updated',
                          comments=comment, user=user)
        db.session.commit()
        return True, None

    if action and action not in ITEM_ACTIONS:
        return False, 'Invalid action.'

    item.status = action if action else 'pending'
    item.action_note = comment or None
    item.is_delayed = (action == 'test_delayed')

    # Any action on a verified test means rework — unlock it so it
    # re-enters the results/verify pipeline (per-item only).
    if action and item.is_verified:
        item.verified_at = None
        item.verified_by_id = None

    log_test_activity(
        item,
        ITEM_ACTIONS.get(action) or 'Comment Updated',
        comments=comment, user=user)

    db.session.commit()
    log_action(
        'update', 'order_item', item.id,
        f'Set action "{ITEM_ACTIONS.get(action, "Select Here")}" '
        f'on item {item.id} of order {order.order_code}',
        extra={'order_id': order.id, 'action': action or None},
    )
    return True, None


# ============================================================
# WhatsApp report notification (wa.me click-to-chat)
# ============================================================
def _wa_phone(raw):
    """Normalize a phone number to wa.me international digits (no '+')."""
    import re
    digits = re.sub(r'\D', '', raw or '')
    if not digits:
        return ''
    if digits.startswith('00'):
        digits = digits[2:]
    # Pakistani local format 03XXXXXXXXX -> 923XXXXXXXXX
    if digits.startswith('0') and len(digits) == 11:
        digits = '92' + digits[1:]
    return digits


def whatsapp_report_link(order, item, lab=None):
    """Build a wa.me click-to-chat link notifying the patient that a
    test report is ready.

    Returns None when the patient has no usable phone number.
    NOTE: wa.me supports prefilled text only — the PDF cannot be attached
    until the official WhatsApp Business API is integrated. `lab` is the
    template-injected branding dict (avoids a DB hit per row).
    """
    from urllib.parse import quote

    phone_raw = (order.patient_display_phone
                 or (order.patient.phone if order.patient else '') or '')
    phone = _wa_phone(phone_raw)
    if not phone:
        return None

    if lab is None:
        from core.branding import get_branding
        b = get_branding()
        lab = {'name': b.lab_name, 'phone': b.phone, 'address': b.address}
    lab_name = lab.get('name') or 'our laboratory'
    lab_phone = lab.get('phone') or ''
    lab_addr = lab.get('address') or ''

    test_name = item.test.name if item.test else f'Test {item.id}'
    patient_name = order.patient_display_name or 'there'

    msg = (
        f'Assalam-o-Alaikum {patient_name},\n\n'
        f'Your test report "{test_name}" for Lab #{order.order_code} '
        f'at {lab_name} is ready.\n\n'
        f'Please collect your report from {lab_name}'
    )
    if lab_addr:
        msg += f' ({lab_addr})'
    if lab_phone:
        msg += f' or call {lab_phone}'
    msg += '.\n\nThank you.'

    return f'https://wa.me/{phone}?text={quote(msg)}'


def whatsapp_order_link(order, lab=None):
    """Build a wa.me click-to-chat link sending the patient a welcome
    message with their booked tests and bill summary at registration.

    Returns None when the patient has no usable phone number.
    NOTE: wa.me supports prefilled text only — no PDF/bill attachment
    until the official WhatsApp Business API is integrated.
    """
    from urllib.parse import quote

    phone_raw = (order.patient_display_phone
                 or (order.patient.phone if order.patient else '') or '')
    phone = _wa_phone(phone_raw)
    if not phone:
        return None

    if lab is None:
        from core.branding import get_branding
        b = get_branding()
        lab = {'name': b.lab_name, 'phone': b.phone, 'address': b.address}
    lab_name = lab.get('name') or 'our laboratory'
    lab_phone = lab.get('phone') or ''
    lab_addr = lab.get('address') or ''

    patient_name = order.patient_display_name or 'there'

    def _money(v):
        return f'Rs. {v:,.0f}'

    lines = []
    billable = [
        it for it in order.top_level_items
        if it.test is not None and not (it.test.name or '').startswith('**')
    ]
    shown = billable[:12]
    for it in shown:
        name = it.test.name
        if it.has_children:
            name += ' (Panel)'
        lines.append(f'\u2022 {name} — {_money(it.price or 0)}')
    if len(billable) > len(shown):
        lines.append(f'\u2022 ... and {len(billable) - len(shown)} more tests')

    msg = (
        f'Assalam-o-Alaikum {patient_name},\n\n'
        f'Welcome to {lab_name}! Your registration is complete.\n\n'
        f'Lab #: {order.order_code}'
    )
    if order.patient and order.patient.patient_code:
        msg += f'  |  Patient No: {order.patient.patient_code}'
    msg += '\n\nBooked Tests:\n' + '\n'.join(lines)
    msg += (
        f'\n\nBill Summary:\n'
        f'Subtotal: {_money(order.subtotal)}\n'
    )
    if (order.discount_value or 0) > 0:
        msg += f'Discount: {_money(order.discount_value)}\n'
    msg += (
        f'Total: {_money(order.final_total)}\n'
        f'Paid: {_money(order.paid_amount)}\n'
        f'Balance: {_money(order.balance_due)}\n\n'
        f'Please bring Lab # {order.order_code} when your sample is collected.\n\n'
        f'{lab_name}'
    )
    if lab_addr:
        msg += f' | {lab_addr}'
    if lab_phone:
        msg += f' | {lab_phone}'
    msg += '\n\nThank you.'

    return f'https://wa.me/{phone}?text={quote(msg)}'


def recalculate_commissions(date_from=None, date_to=None):
    """Recalculate commission for existing orders.

    Uses each order's current referred_by_name and the referral's CURRENT
    commission %. Returns (updated_count, total_amount).

    If date range given, only touches orders in that range.
    """
    from modules.orders.models import Order, OrderStatus
    from modules.referrals.models import Referral
    from sqlalchemy import func as _f

    query = Order.query.filter(Order.status != OrderStatus.CANCELLED)
    if date_from:
        query = query.filter(_f.date(Order.created_at) >= date_from)
    if date_to:
        query = query.filter(_f.date(Order.created_at) <= date_to)

    orders = query.all()

    # Cache referral pcts
    pcts = {r.name.lower(): (r.commission_percent or 0) for r in Referral.query.all()}

    updated = 0
    total = 0.0
    for o in orders:
        if not o.referred_by_name:
            continue
        pct = pcts.get(o.referred_by_name.lower())
        if not pct:
            continue
        _sub = o.subtotal or 0
        _disc = o.discount_value or 0
        new_amount = round(max(0.0, (_sub * (pct / 100.0)) - _disc), 2)
        if abs((o.commission_amount or 0) - new_amount) > 0.001:
            o.commission_amount = new_amount
            updated += 1
            total += new_amount

    db.session.commit()
    log_action('recalc', 'order', 0,
               f'Recalculated commission for {updated} orders — total {total:.2f}')
    return updated, round(total, 2)


_UNIT_ALIASES = {'d':'days','day':'days','days':'days','w':'weeks','week':'weeks','weeks':'weeks','m':'months','mo':'months','month':'months','months':'months','y':'years','yr':'years','year':'years','years':'years'}

def _parse_age(form):
    v = form.get('age_value', type=int)
    u = (form.get('age_unit') or '').strip().lower()
    u = _UNIT_ALIASES.get(u, 'years')
    if v is not None and v >= 0:
        return v, u
    a = form.get('age', type=float)
    if a:
        return int(round(a)), 'years'
    y = form.get('age_years', type=int) or 0
    m = form.get('age_months', type=int) or 0
    d = form.get('age_days', type=int) or 0
    if d and not y and not m: return d, 'days'
    if m and not y: return m, 'months'
    if y: return y, 'years'
    return None, None

def _to_years(value, unit):
    if value is None: return None
    return {'days':value/365.0,'weeks':value/52.0,'months':value/12.0,'years':float(value)}.get(unit or 'years', float(value))
