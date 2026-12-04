"""
Order / Patient Registration routes.

Cross-module model imports are done INSIDE functions (lazy imports)
to prevent circular-import chains at startup.

Routes are thin: parse request â†’ call service â†’ flash â†’ redirect.
Business logic lives in services.py; query building in queries.py.
"""
from datetime import datetime, date, timedelta

from flask import (
    render_template, request, redirect, url_for, flash, abort, jsonify
)
from flask_login import login_required, current_user

from core.decorators import permission_required
from core.helpers import utc_to_local_dt, utc_to_local_input
from . import orders_bp
from .models import Order, OrderItem, OrderStatus
from . import queries as q
from . import services as svc


# ---------- Helpers ----------
def _get_order_or_404(order_id):
    order = Order.query.get(order_id)
    if not order:
        abort(404)
    return order

def build_lab_rate_map():
    """Return {lab_id_str: {test_id_str: discount_pct}} for all labs with rate lists."""
    from modules.tests.models import RateCategoryTest, RateCategoryDeptRate, Test
    from modules.laboratories.models import Laboratory

    labs = Laboratory.query.filter(Laboratory.rate_category_id.isnot(None)).all()
    if not labs:
        return {}

    rc_ids = {lab.rate_category_id for lab in labs}

    dept_cache = {}
    test_cache = {}
    for rc in rc_ids:
        dept_cache[rc] = {r.department_id: float(r.discount_percent or 0)
                          for r in RateCategoryDeptRate.query.filter_by(rate_category_id=rc).all()}
        test_cache[rc] = {r.test_id: float(r.discount_percent)
                          for r in RateCategoryTest.query.filter_by(rate_category_id=rc).all()
                          if r.discount_percent is not None}

    test_dept = {t.id: t.category_id
                 for t in Test.query.filter(Test.category_id.isnot(None)).all()}

    result = {}
    for lab in labs:
        rc = lab.rate_category_id
        dept_map = dept_cache.get(rc, {})
        test_map = test_cache.get(rc, {})
        per_test = {}
        for tid, dept_id in test_dept.items():
            pct = test_map[tid] if tid in test_map else dept_map.get(dept_id, 0.0)
            if pct and pct > 0:
                per_test[str(tid)] = pct
        result[str(lab.id)] = per_test
    return result



# ============================================================
# DAILY LEDGER
# ============================================================
@orders_bp.route('/')
@login_required
@permission_required('view_orders')
def list_orders():
    today = date.today()

    date_from_str = request.args.get('date_from', '').strip() or today.replace(day=1).strftime('%Y-%m-%d')
    date_to_str = request.args.get('date_to', '').strip() or today.strftime('%Y-%m-%d')

    date_from = q.parse_date(date_from_str) or today
    date_to = q.parse_date(date_to_str) or today
    date_from_str = date_from.strftime('%Y-%m-%d')
    date_to_str = date_to.strftime('%Y-%m-%d')

    search = request.args.get('q', '').strip()
    status = request.args.get('status', '').strip()
    paid_filter = request.args.get('paid', '').strip()

    orders, stats = q.get_ledger_orders(
        q=search, status=status, paid_filter=paid_filter,
        date_from=date_from, date_to=date_to,
    )

    from datetime import timedelta
    from calendar import monthrange

    today_d   = date.today()
    yesterday = (today_d - timedelta(days=1)).isoformat()
    last7     = (today_d - timedelta(days=6)).isoformat()   # last 7 days inclusive of today
    last30    = (today_d - timedelta(days=29)).isoformat()
    month_start = today_d.replace(day=1).isoformat()

    return render_template(
        'orders/list.html',
        orders=orders,
        q=search,
        status=status,
        paid_filter=paid_filter,
        statuses=OrderStatus.CHOICES,
        date_from=date_from_str,
        date_to=date_to_str,
        stats=stats,
        today=today_d.isoformat(),
        yesterday=yesterday,
        last7=last7,
        last30=last30,
        month_start=month_start,
    )


# ============================================================
# NEW ORDER
# ============================================================
@orders_bp.route('/new', methods=['GET', 'POST'])
@login_required
@permission_required('create_order')
def new_order():
    from modules.billing.models import PaymentMethod
    from modules.form_settings.helpers import get_form_config
    from modules.patients.models import Patient
    from modules.orders.models import Order

    if request.method == 'POST':
        return _handle_new_order_post()

    # ---------- Revisit prefill ----------
    prefill_patient = None
    prefill_tests = []
    revisit_order = None
    skipped_count = 0

    pid = request.args.get('patient_id', type=int)
    revisit_from = request.args.get('revisit_from', type=int)

    if pid:
        prefill_patient = Patient.query.get(pid)

    if revisit_from:
        revisit_order = Order.query.get(revisit_from)
        if revisit_order and prefill_patient is None:
            prefill_patient = revisit_order.patient

        if revisit_order:
            for item in revisit_order.top_level_items:
                t = item.test
                if not t or not t.is_active:
                    skipped_count += 1
                    continue
                prefill_tests.append({
                    'id': t.id,
                    'code': t.code,
                    'name': t.name,
                    'price': t.price or 0,
                    'is_panel': bool(t.is_panel),
                    'parameter_count': len(t.get_parameters()) if t.is_panel else 0,
                })

    from modules.tests.models import Test
    packages = (Test.query
                .filter(Test.is_active == True,
                        Test.result_format == 'package')
                .order_by(Test.name.asc()).all())

    return render_template(
        'orders/new.html',
        packages=packages,
        rate_map=build_lab_rate_map(),
        config=get_form_config(),
        doctors=q.get_doctors(),
        payment_methods=PaymentMethod.CHOICES,
        payment_method_labels=PaymentMethod.LABELS,
        now=utc_to_local_dt(None),
        prefill_patient=prefill_patient,
        prefill_tests=prefill_tests,
        revisit_order=revisit_order,
        skipped_count=skipped_count,
    )


def _handle_new_order_post():
    from modules.patients.models import Patient
    from modules.tests.models import Test

    form = request.form
    patient_id = form.get('patient_id', type=int)

    # ---------- 1. Patient ----------
    if patient_id:
        patient = Patient.query.get(patient_id)
        if not patient:
            flash('Patient not found.', 'danger')
            return redirect(url_for('orders.new_order'))
    else:
        try:
            patient = svc.create_patient(form)
        except ValueError as e:
            flash(str(e), 'danger')
            return redirect(url_for('orders.new_order'))

    # ---------- 1b. Patient photo (optional) ----------
    photo = request.files.get('patient_picture')
    if photo and photo.filename:
        from modules.patients.services import save_patient_photo
        from extensions import db
        try:
            if save_patient_photo(patient, photo):
                db.session.commit()
        except ValueError as e:
            flash(str(e), 'warning')

    # ---------- 2. Tests ----------
    test_ids = form.getlist('test_ids', type=int)
    if not test_ids:
        flash('Please select at least one test.', 'danger')
        return redirect(url_for('orders.new_order'))

    tests = Test.query.filter(
        Test.id.in_(test_ids),
        Test.is_active == True,  # noqa: E712
    ).all()
    if not tests:
        flash('No valid tests selected.', 'danger')
        return redirect(url_for('orders.new_order'))

    # ---------- 3. Create order ----------
    try:
        order = svc.create_order(patient, tests, form, current_user)
    except ValueError as e:
        flash(str(e), 'danger')
        return redirect(url_for('orders.new_order'))

    # Warn if the discount wiped the full amount
    if order.subtotal > 0 and order.final_total <= 0.01:
        flash(
            'Note: order ' + order.order_code +
            ' has a 100pct discount - Rs 0 is due.',
            'warning',
        )
    flash(
        f'Lab # {order.order_code} created for {patient.full_name} '
        f'â€” Total: {order.final_total:.2f}',
        'success',
    )
    # Show the printable bill first; user clicks Continue for the order
    return redirect(url_for('orders.print_order', order_id=order.id, copy='both'))


# ============================================================
# AJAX APIs
# ============================================================
@orders_bp.route('/api/patient-lookup')
@login_required
def api_patient_lookup():
    phone = request.args.get('phone', '').strip()
    query = request.args.get('q', '').strip()
    return jsonify(q.lookup_patients(phone=phone, query=query))


@orders_bp.route('/api/test-search')
@login_required
def api_test_search():
    query = request.args.get('q', '').strip()
    return jsonify(q.search_tests(query))


@orders_bp.route('/api/doctors')
@login_required
def api_doctors():
    return jsonify(q.get_doctors())


@orders_bp.route('/api/test-prices')
@login_required
def api_test_prices():
    return jsonify(q.test_price_map())


@orders_bp.route('/item/<int:item_id>/action', methods=['POST'])
@login_required
@permission_required('update_order_status')
def update_item_action(item_id):
    """AJAX: save the per-test action + comment from the Daily Ledger
    expandable rows. Returns JSON; the page updates the row in place."""
    item = OrderItem.query.get_or_404(item_id)
    action = request.form.get('action', '').strip()
    comment = request.form.get('comment', '').strip()
    action_touched = request.form.get('action_touched', '1') == '1'

    ok, error = svc.update_item_action(
        item, action, comment, current_user,
        action_touched=action_touched)
    if not ok:
        return jsonify({'ok': False, 'error': error}), 400

    return jsonify({
        'ok': True,
        'status': item.status,
        'action_note': item.action_note,
        'is_delay': bool(item.is_delayed),
    })


# ============================================================
# TEST COMMENTS / ACTIVITY LOG (popup)
# ============================================================
@orders_bp.route('/test-comments/<int:item_id>')
@login_required
@permission_required('view_orders')
def test_comments(item_id):
    """Standalone popup: audit trail for one child test item."""
    item = OrderItem.query.get_or_404(item_id)
    order = item.order
    from .models import TestActivityLog
    logs = (TestActivityLog.query
            .filter_by(order_item_id=item.id)
            .order_by(TestActivityLog.created_at.asc(),
                      TestActivityLog.id.asc())
            .all())
    patient = order.patient if order else None
    reference = None
    if order:
        reference = order.consultant_name
    return render_template(
        'orders/test_comments.html',
        item=item, order=order, patient=patient, logs=logs,
        reference=reference, client_ip=request.remote_addr,
    )


# ============================================================
# VIEW / PRINT / STATUS / CANCEL
# ============================================================
@orders_bp.route('/<int:order_id>')
@login_required
@permission_required('view_orders')
def view_order(order_id):
    order = _get_order_or_404(order_id)
    return render_template(
        'orders/view.html',
        order=order,
        statuses=OrderStatus.CHOICES,
    )


@orders_bp.route('/<int:order_id>/print')
@login_required
@permission_required('view_orders')
def print_order(order_id):
    order = _get_order_or_404(order_id)

    # Bills/receipts are always printable. Balance-due blocking lives in
    # reports.view_pdf (report handout), not here.

    copy = request.args.get('copy', 'both').strip().lower()
    if copy not in ('patient', 'lab', 'both'):
        copy = 'both'

    auto = request.args.get('auto', '0') == '1'

    return render_template(
        'orders/print.html',
        order=order,
        timedelta=timedelta,
        copy=copy,
        auto=auto,
    )


@orders_bp.route('/<int:order_id>/status', methods=['POST'])
@login_required
@permission_required('update_order_status')
def change_status(order_id):
    order = _get_order_or_404(order_id)
    new_status = request.form.get('status', '').strip()

    if not svc.change_order_status(order, new_status, current_user):
        flash('Invalid status.', 'danger')
        return redirect(url_for('orders.view_order', order_id=order.id))

    flash(f'Lab # {order.order_code} status updated to "{new_status}".', 'success')
    return redirect(url_for('orders.view_order', order_id=order.id))


@orders_bp.route('/<int:order_id>/pay', methods=['POST'])
@login_required
@permission_required('record_payment')
def mark_paid(order_id):
    order = _get_order_or_404(order_id)
    svc.set_paid(order, True, current_user)
    flash('Payment flag set.', 'success')
    return redirect(url_for('orders.view_order', order_id=order.id))


@orders_bp.route('/<int:order_id>/unpay', methods=['POST'])
@login_required
@permission_required('record_payment')
def mark_unpaid(order_id):
    order = _get_order_or_404(order_id)
    svc.set_paid(order, False, current_user)
    flash('Payment flag removed.', 'info')
    return redirect(url_for('orders.view_order', order_id=order.id))


@orders_bp.route('/<int:order_id>/cancel', methods=['POST'])
@login_required
@permission_required('cancel_order')
def cancel_order(order_id):
    """Cancel an order and auto-refund any amount paid."""
    order = _get_order_or_404(order_id)
    reason = (request.form.get('reason') or '').strip()

    ok, error, refund = svc.cancel_order(order, reason, current_user)
    if not ok:
        flash(error, 'warning')
    else:
        if refund > 0:
            flash(
                f'Order {order.order_code} cancelled. '
                f'Refunded {refund:.2f} to patient.',
                'info',
            )
        else:
            flash(f'Order {order.order_code} cancelled. Nothing to refund.', 'info')
    return redirect(url_for('orders.view_order', order_id=order.id))


# ============================================================
# PATHOLOGIST APPROVAL / CORRECTION
# ============================================================
@orders_bp.route('/<int:order_id>/approve', methods=['POST'])
@login_required
def approve_report(order_id):
    if not (current_user.is_authenticated and current_user.can('verify_results')):
        flash('Only a pathologist or admin can approve reports.', 'danger')
        return redirect(url_for('orders.view_order', order_id=order_id))

    order = _get_order_or_404(order_id)
    ok, error = svc.approve_order(order, current_user)

    if not ok:
        flash(error, 'warning')
    else:
        flash(f'Report {order.order_code} approved.', 'success')
    return redirect(url_for('orders.view_order', order_id=order.id))


@orders_bp.route('/<int:order_id>/send-back', methods=['POST'])
@login_required
def send_back(order_id):
    if not (current_user.is_authenticated and current_user.can('verify_results')):
        flash('Only a pathologist or admin can send back reports.', 'danger')
        return redirect(url_for('orders.view_order', order_id=order_id))

    order = _get_order_or_404(order_id)
    reason = (request.form.get('reason') or '').strip()

    ok, error = svc.send_back_order(order, reason, current_user)
    if not ok:
        flash(error, 'warning')
    else:
        flash(f'Report {order.order_code} sent back for correction.', 'info')
    return redirect(url_for('orders.view_order', order_id=order.id))



@orders_bp.route('/api/laboratory-search')
@login_required
def api_laboratory_search():
    """Return laboratory suggestions matching ?q=."""
    from modules.laboratories.queries import search_laboratories
    query = request.args.get('q', '').strip()
    results = search_laboratories(query)
    return jsonify([
        {
            'id': r.id,
            'name': r.name,
            'discount_percent': r.discount_percent,
            'commission_percent': r.commission_percent,
        }
        for r in results
    ])


@orders_bp.route('/api/referral-search')
@login_required
def api_referral_search():
    """Return referral suggestions matching ?q=."""
    from modules.referrals.queries import search_referrals
    query = request.args.get('q', '').strip()
    results = search_referrals(query)
    return jsonify([
        {
            'name': r.name,
            'clinic': r.clinic or '',
            'phone': r.phone or '',
            'times_used': r.times_used or 0,
        }
        for r in results
    ])

# ============================================================
# Edit / Unlock / Un-cancel
# ============================================================
@orders_bp.route('/<int:order_id>/edit', methods=['GET', 'POST'])
@login_required
@permission_required('update_order_status')
def edit_order(order_id):
    """Edit order via the full registration form (orders/new.html in edit mode)."""
    from modules.billing.models import PaymentMethod
    from modules.form_settings.helpers import get_form_config
    from modules.tests.models import Test

    order = _get_order_or_404(order_id)

    if order.status == OrderStatus.CANCELLED:
        flash('Cancelled orders cannot be edited.', 'warning')
        return redirect(url_for('orders.view_order', order_id=order.id))

    if order.has_any_results and not order.edit_unlocked:
        flash('Results already entered. Ask an admin to unlock this order first.', 'warning')
        return redirect(url_for('orders.view_order', order_id=order.id))

    if request.method == 'POST':
        test_ids = request.form.getlist('test_ids', type=int)
        ok, error = svc.update_order_full(order, request.form, test_ids, current_user)
        if not ok:
            flash(error, 'warning')
            return redirect(url_for('orders.edit_order', order_id=order.id))
        flash(f'Order {order.order_code} updated.', 'success')
        return redirect(url_for('orders.view_order', order_id=order.id))

    # ---------- GET: render the full registration form pre-populated ----------
    packages = (Test.query
                .filter(Test.is_active == True,
                        Test.result_format == 'package')
                .order_by(Test.name.asc()).all())

    # Existing top-level tests for the basket ('**' markers excluded —
    # they are panel children, not orderable lines)
    edit_tests = []
    for item in order.top_level_items:
        t = item.test
        if not t or (t.name or '').strip().startswith('**'):
            continue
        edit_tests.append({
            'id': t.id,
            'code': t.code or '',
            'name': t.name or '',
            'price': float(item.price or t.price or 0),
            'is_panel': bool(t.is_panel),
            'parameter_count': len(t.get_parameters()) if t.is_panel else 0,
            'reporting_date': (item.reporting_date.strftime('%Y-%m-%dT%H:%M')
                               if item.reporting_date else ''),
            'sample_type': item.sample_type or (t.sample_type or ''),
            'company_rate': (float(item.company_rate)
                             if item.company_rate is not None else ''),
            'order_item_id': item.id,
            'locked': bool(item.has_result),
            'is_outsourced': bool(getattr(t, 'is_outsourced', False)),
            'max_discount_percent': (float(t.max_discount_percent)
                                     if getattr(t, 'max_discount_percent', None) is not None else None),
        })

    patient = order.patient
    age_value = order.patient_age_value
    age_unit = order.patient_age_unit
    if age_value is None and patient is not None:
        age_value = patient.age_value
        age_unit = patient.age_unit
    if age_value is None and order.patient_age:
        age_value = order.patient_age
        age_unit = 'years'
    edit_patient = {
        'id': order.patient_id,
        'code': patient.patient_code if patient else '',
        'name': order.patient_display_name or (patient.full_name if patient else ''),
        'age': order.patient_display_age,
        'age_value': age_value,
        'age_unit': age_unit or 'years',
        'gender': order.patient_display_gender,
        'phone': order.patient_display_phone,
        'email': order.patient_display_email,
        'address': order.patient_display_address,
        'blood_group': order.patient_display_blood_group,
        'mrn': patient.mrn if patient else '',
        'dob': (order.patient_dob.strftime('%Y-%m-%d')
                if order.patient_dob else ''),
    }

    last_payment = max(order.payments, key=lambda p: p.id or 0, default=None)
    edit_meta = {
        'order_code': order.order_code,
        'referred_by': (order.consultant_name or ''),
        'company_id': order.company_id or '',
        'company_name': order.company_name or '',
        'sample_date': utc_to_local_input(
            order.sample_collected_at or order.created_at),
        'notes': order.notes or '',
        'discount_type': order.discount_type or 'amount',
        'discount_percent': order.discount_percent or 0,
        'discount_amount': order.discount_amount or 0,
        'discount_reason': order.discount_reason or '',
        'paid_amount': round(order.paid_amount or 0, 2),
        'payment_method': last_payment.method if last_payment else '',
        'payment_reference': last_payment.reference if last_payment else '',
        'subtotal': order.subtotal,
        'final_total': order.final_total,
    }

    return render_template(
        'orders/new.html',
        packages=packages,
        rate_map=build_lab_rate_map(),
        config=get_form_config(),
        doctors=q.get_doctors(),
        payment_methods=PaymentMethod.CHOICES,
        payment_method_labels=PaymentMethod.LABELS,
        now=utc_to_local_dt(order.sample_collected_at or order.created_at),
        prefill_patient=None,
        prefill_tests=[],
        revisit_order=None,
        skipped_count=0,
        edit_order=order,
        edit_data={'patient': edit_patient, 'meta': edit_meta, 'tests': edit_tests},
    )


@orders_bp.route('/<int:order_id>/unlock', methods=['POST'])
@login_required
@permission_required('update_order_status')
def unlock_order(order_id):
    if not (current_user.is_authenticated and current_user.can('manage_orders')):
        flash('Only admins can unlock orders.', 'danger')
        return redirect(url_for('orders.view_order', order_id=order_id))
    order = _get_order_or_404(order_id)
    ok, error = svc.unlock_order(order, current_user)
    flash(error if not ok else f'Order {order.order_code} unlocked for editing.',
          'warning' if not ok else 'info')
    return redirect(url_for('orders.view_order', order_id=order.id))


@orders_bp.route('/<int:order_id>/lock', methods=['POST'])
@login_required
@permission_required('update_order_status')
def lock_order(order_id):
    order = _get_order_or_404(order_id)
    svc.lock_order(order, current_user)
    flash(f'Order {order.order_code} locked again.', 'info')
    return redirect(url_for('orders.view_order', order_id=order.id))


@orders_bp.route('/<int:order_id>/un-cancel', methods=['POST'])
@login_required
@permission_required('update_order_status')
def un_cancel_order(order_id):
    if not (current_user.is_authenticated and current_user.can('manage_orders')):
        flash('Only admins can un-cancel orders.', 'danger')
        return redirect(url_for('orders.view_order', order_id=order_id))
    order = _get_order_or_404(order_id)
    ok, error, restored = svc.un_cancel_order(order, current_user)
    if not ok:
        flash(error, 'warning')
    else:
        msg = f'Order {order.order_code} restored to COMPLETED.'
        if restored > 0:
            msg += f' Reversed refund: {restored:.2f}.'
        flash(msg, 'success')
    return redirect(url_for('orders.view_order', order_id=order.id))


@orders_bp.route('/api/patient-last-order')
@login_required
def api_patient_last_order():
    """Return the most recent completed/approved order for a patient.

    Includes: order code, date, and tests (only active ones).
    Skips archived tests silently.
    """
    from modules.orders.models import Order, OrderItem, OrderStatus
    from modules.tests.models import Test

    patient_id = request.args.get('patient_id', type=int)
    if not patient_id:
        return jsonify({'ok': False, 'error': 'patient_id required'}), 400

    # Most recent order that has results (completed or approved)
    order = (Order.query
             .filter(Order.patient_id == patient_id)
             .filter(Order.status.in_([OrderStatus.COMPLETED, OrderStatus.APPROVED]))
             .order_by(Order.id.desc())
             .first())

    if not order:
        return jsonify({'ok': True, 'found': False})

    # Collect top-level tests (active only)
    items_out = []
    skipped = 0
    for item in order.top_level_items:
        t = item.test
        if not t or not t.is_active:
            skipped += 1
            continue
        items_out.append({
            'id': t.id,
            'code': t.code,
            'name': t.name,
            'price': t.price or 0,
            'is_panel': bool(t.is_panel),
            'parameter_count': len(t.get_parameters()) if t.is_panel else 0,
        })

    return jsonify({
        'ok': True,
        'found': True,
        'order_id': order.id,
        'order_code': order.order_code,
        'created_at': order.created_at.strftime('%d-%b-%Y') if order.created_at else '',
        'tests': items_out,
        'skipped': skipped,
    })


@orders_bp.route('/api/test-children/<int:test_id>')
@login_required
def api_test_children(test_id):
    from modules.tests.models import Test, PanelParameter
    t = Test.query.get_or_404(test_id)
    children = []
    links = (PanelParameter.query
             .filter_by(panel_id=t.id)
             .order_by(PanelParameter.sort_order.asc()).all())
    for link in links:
        c = Test.query.get(link.test_id)
        if c:
            children.append({
                'id': c.id, 'code': c.code, 'name': c.name,
                'price': float(c.price or 0),
            })
    return jsonify({
        'id': t.id, 'code': t.code, 'name': t.name,
        'children': children,
    })
