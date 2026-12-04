"""Results entry, listing, and patient history routes.

Routes are thin: parse request â†’ call service â†’ flash â†’ redirect.
Business logic lives in services.py; query building in queries.py.
"""
from extensions import db
from flask import render_template, redirect, url_for, flash, request
from flask_login import login_required, current_user

from core.decorators import permission_required
from modules.results import results_bp
from modules.orders.models import Order, OrderItem, OrderStatus
from . import queries as q
from . import services as svc


# ============================================================
# PENDING RESULTS LIST
# ============================================================
@results_bp.route('/')
@login_required
@permission_required('view_results')
def index():
    """Pending results â€” grouped by ORDER.

    Shows ONE row per order. Expanding the row (click [+]) reveals
    the top-level tests that still need technician action:

      - Missing results (not yet entered)
      - Panels with missing children
      - Any item sent back for correction

    Items already verified by a pathologist are hidden.

    Query params:
      ?q=...       search by Lab #, patient name, patient code
      ?order=...   filter: 'empty' or 'incomplete'
    """
    search = request.args.get('q', '').strip()
    order_filter = request.args.get('order', '').strip()
    date_from_raw = request.args.get('date_from', '').strip()
    date_to_raw = request.args.get('date_to', '').strip()

    from datetime import datetime as _dt, date as _date
    def _parse(d):
        try:
            return _dt.strptime(d, '%Y-%m-%d').date()
        except (ValueError, TypeError):
            return None

    # Defaults: From = 1st of current month, To = today
    today = _date.today()
    month_start = today.replace(day=1)
    date_from = _parse(date_from_raw) or month_start
    date_to = _parse(date_to_raw) or today

    pending_orders = q.list_pending_orders(
        search, order_filter, date_from=date_from, date_to=date_to)

    return render_template(
        'results/index.html',
        pending_orders=pending_orders,
        q=search,
        order_filter=order_filter,
        date_from=date_from.strftime('%Y-%m-%d'),
        date_to=date_to.strftime('%Y-%m-%d'),
    )


# ============================================================
# ENTER RESULTS
# ============================================================
@results_bp.route('/enter/<int:order_id>', methods=['GET', 'POST'])
@login_required
@permission_required('enter_results')
def enter(order_id):
    """Enter or update results for every item in an order.

    On POST: delegates to services.save_order_results, then flashes
    and redirects based on the outcome ('reset' vs 'saved').
    """
    order = Order.query.get_or_404(order_id)

    if request.method == 'POST':
        mode, order = svc.save_order_results(order, request.form, None)

        if mode == 'reset':
            flash(
                f'Results updated for Lab # {order.order_code}. '
                f'The report must be re-approved.',
                'warning',
            )
            return redirect(url_for('orders.view_order', order_id=order.id))

        flash(f'Results saved for Lab # {order.order_code}.', 'success')
        return redirect(url_for('results.index'))

    # Verified (approved) items are hidden by default — they still
    # require no result entry. ?show_verified=1 reveals them read-only.
    show_verified = request.args.get('show_verified') == '1'
    from modules.orders.services import RESULTS_EXCLUDED
    top_items = order.top_level_items
    verified_items = [i for i in top_items if i.is_verified]
    # Stay-in-place holds and received-not-started tests are held out
    # of result entry.
    active_items = [i for i in top_items
                    if not i.is_verified and i.status not in RESULTS_EXCLUDED]
    items = top_items if show_verified else active_items

    return render_template(
        'results/enter.html',
        order=order,
        items=items,
        verified_items=verified_items,
        active_items=active_items,
        show_verified=show_verified,
    )


# ============================================================
# REPORT
# ============================================================
@results_bp.route('/report/<int:order_id>')
@login_required
@permission_required('view_results')
def report(order_id):
    """Printable result report for an order."""
    order = Order.query.get_or_404(order_id)
    from core.models import ReportSignature
    from modules.tests.models import TestCategory, LabDepartment

    dept_ids = set()
    try:
        dept_by_name = {d.name.lower(): d.id for d in LabDepartment.query.all()}
        for item in (order.items or []):
            test = getattr(item, 'test', None)
            if test is None:
                continue
            cat_id = getattr(test, 'category_id', None)
            if not cat_id:
                continue
            cat = TestCategory.query.get(cat_id)
            if not cat:
                continue
            # Match category name to department name (case-insensitive)
            did = dept_by_name.get((cat.name or '').lower())
            if did:
                dept_ids.add(did)
    except Exception:
        dept_ids = set()

    sigs = ReportSignature.for_departments(dept_ids if dept_ids else None)
    from modules.results.models import Result as _Result
    from modules.tests.models import PcrTemplate as _PcrTemplate
    _item_ids = [it.id for it in (order.items or [])]
    results_by_item = {r.order_item_id: r for r in _Result.query.filter(_Result.order_item_id.in_(_item_ids)).all()} if _item_ids else {}
    _pcr_ids = {it.test_id for it in (order.items or []) if (getattr(getattr(it, 'test', None), 'result_format', '') or '').lower() in ('pcr', 'pcr_quant', 'molecular')}
    pcr_tpl_by_test = {t.test_id: t for t in _PcrTemplate.query.filter(_PcrTemplate.test_id.in_(_pcr_ids)).all()} if _pcr_ids else {}

    trends = {}
    try:
        from modules.reports.queries import build_previous_map
        from modules.reports.trends import build_trends
        _pmap, _dlabels = build_previous_map(order.patient_id, order.id, limit=2)
        trends = build_trends(order, _pmap)
    except Exception:
        trends = {}

    return render_template('results/report.html', order=order, report_signatures=sigs, results_by_item=results_by_item, pcr_tpl_by_test=pcr_tpl_by_test, trends=trends)


# ============================================================
# CLEAR SINGLE RESULT
# ============================================================
@results_bp.route('/clear/<int:item_id>', methods=['POST'])
@login_required
@permission_required('enter_results')
def clear_result(item_id):
    """Clear the result_value and result_notes of a single OrderItem."""
    item = OrderItem.query.get_or_404(item_id)
    try:
        order, was_approved = svc.clear_result_value(item, None)
    except ValueError as e:
        flash(str(e), 'warning')
        # Try to redirect to the order if we can find it
        order = item.order
        if order:
            return redirect(url_for('orders.view_order', order_id=order.id))
        return redirect(url_for('results.index'))

    if was_approved:
        flash(
            f'Result cleared for Lab # {order.order_code}. '
            f'The report must be re-approved.',
            'warning',
        )
    else:
        flash(f'Result cleared for Lab # {order.order_code}.', 'info')

    return redirect(url_for('results.enter', order_id=order.id))


# ============================================================
# PATIENT HISTORY
# ============================================================
@results_bp.route('/history/<int:patient_id>')
@login_required
@permission_required('view_results')
def patient_history(patient_id):
    """Show all past results for a patient, ordered newest first."""
    from modules.patients.models import Patient
    from modules.results.validators import check_result as check_flag

    patient = Patient.query.get_or_404(patient_id)
    orders = svc.get_patient_orders(patient.id)

    return render_template(
        'results/history.html',
        patient=patient,
        orders=orders,
        check_flag=check_flag,
    )

# ============================================================
# PCR-STYLE RESULT ENTRY  (per item)
# ============================================================
@results_bp.route('/item/<int:item_id>/pcr', methods=['GET', 'POST'])
@login_required
@permission_required('enter_results')
def enter_pcr(item_id):
    """ADAM-style extended entry: specimen, viral load, tabs with
    Method / Suggestion / Interpretation / Comments."""
    item = OrderItem.query.get_or_404(item_id)
    from modules.orders.services import RESULTS_EXCLUDED, ITEM_ACTIONS
    if item.status in RESULTS_EXCLUDED:
        flash(f'{item.test.name} is not ready for result entry '
              f'({ITEM_ACTIONS.get(item.status, item.status)}) — '
              'it must pass through Sample Receiving / Test In Process first.',
              'warning')
        return redirect(url_for('results.index'))
    from .models import Result
    r = Result.query.filter_by(order_item_id=item.id).first()

    if request.method == 'POST':
        svc.save_pcr_result(item, request.form, None)
        flash(f'PCR details saved for {item.test.name}.', 'success')

        if request.form.get('action') == 'save_conduct':
            return redirect(url_for('results.enter', order_id=item.order_id))
        return redirect(url_for('results.enter_pcr', item_id=item.id))

    return render_template('results/enter_pcr.html', item=item, r=r)

# ============================================================
# PER-TEST RESULT ENTRY (ADAM style ? one test at a time)
# ============================================================
@results_bp.route('/item/<int:item_id>', methods=['GET', 'POST'])
@login_required
@permission_required('enter_results')
def enter_item(item_id):
    """ADAM-style single-test entry page."""
    item = OrderItem.query.get_or_404(item_id)
    from modules.orders.services import RESULTS_EXCLUDED, ITEM_ACTIONS
    if item.status in RESULTS_EXCLUDED:
        flash(f'{item.test.name} is not ready for result entry '
              f'({ITEM_ACTIONS.get(item.status, item.status)}) — '
              'it must pass through Sample Receiving / Test In Process first.',
              'warning')
        return redirect(url_for('results.index'))

    if request.method == 'POST':
        fmt_post = (item.test.result_format or '').lower()
        if fmt_post in ('pcr', 'molecular'):
            svc.save_pcr_result(item, request.form, current_user)
        elif fmt_post in ('culture', 'culture_sensitivity'):
            svc.save_culture_fields(item, request.form, current_user)
            from modules.results.models import Result
            r = Result.query.filter_by(order_item_id=item.id).first()
            if r and not r.value:
                r.value = 'Completed'
                db.session.commit()
        elif fmt_post in ('histopath', 'histopathology', 'histo'):
            svc.save_histopath_fields(item, request.form, current_user)
            db.session.commit()
        else:
            svc.save_item_result(item, request.form, None)

        order = item.order
        from modules.orders.models import OrderStatus
        if order and order.all_results_done and order.status not in (OrderStatus.APPROVED, OrderStatus.CORRECTION):
            order.status = OrderStatus.COMPLETED
            db.session.commit()
        flash(f'Result saved for {item.test.name}.', 'success')
        if request.form.get('conduct'):
            return redirect(url_for('results.enter', order_id=item.order_id))
        return redirect(url_for('results.enter_item', item_id=item.id))

    # Load culture master lists if this test uses them
    antibiotics = []
    bacteria    = []
    fmt = (item.test.result_format or '').lower()
    if fmt in ('culture', 'culture_sensitivity'):
        from core.models import Antibiotic, Bacterium
        from core.models import CultureAntibiotic
        antibiotics = Antibiotic.query.filter_by(is_active=True).order_by(
            Antibiotic.group.asc(), Antibiotic.sort_order.asc()).all()
        bacteria = Bacterium.query.filter_by(is_active=True).order_by(
            Bacterium.sort_order.asc()).all()

        # Load any saved per-antibiotic rows into a dict {ab_id: row}
        saved_rows = CultureAntibiotic.query.filter_by(order_item_id=item.id).all()
    else:
        saved_rows = []

    from modules.results.models import Result as _PcrResult
    r = _PcrResult.query.filter_by(order_item_id=item.id).first()

    tpl = None
    if (item.test.result_format or '').lower() in ('pcr', 'molecular'):
        from modules.tests.models import PcrTemplate
        tpl = PcrTemplate.query.filter_by(test_id=item.test_id).first()

    # Lazily add any panel parameters that were linked after this order was
    # placed, so existing orders pick up new rows (e.g. the panel's own
    # "main test" parameter). Additive only — saved results are untouched.
    svc.ensure_panel_children(item)

    # Sort children by PanelParameter.sort_order if they exist
    from modules.tests.models import PanelParameter
    sorted_children = []
    if getattr(item, 'children', None):
        links = (PanelParameter.query
                 .filter_by(panel_id=item.test_id)
                 .order_by(PanelParameter.sort_order.asc())
                 .all())
        order_map = {link.test_id: link.sort_order for link in links}
        sorted_children = sorted(
            item.children,
            key=lambda c: order_map.get(c.test_id, 9999)
        )

    # Previous results (most recent + second most recent) per test name
    prev_map = {}
    try:
        from modules.reports.queries import build_previous_map
        prev_map, _prev_labels = build_previous_map(
            item.order.patient_id, item.order.id, limit=2)
    except Exception:
        prev_map = {}

    calc_defs = svc.get_calc_defs(item)

    param_count = sum(
        1 for c in (item.children or [])
        if not getattr(c.test, 'is_heading', False)
    )

    return render_template(
        'results/enter_item.html',
        sorted_children=sorted_children,
        param_count=param_count,
        item=item,
        order=item.order,
        r=r,
        tpl=tpl,
        prev_map=prev_map,
        calc_defs=calc_defs,
        antibiotics=antibiotics,
        bacteria=bacteria,
        saved_ab_rows={r.antibiotic_id: r for r in saved_rows},
    )
