"""
Laboratory workflow routes.

The verify queue groups pending items by their parent order, so the
pathologist sees one row per order (expandable) instead of one row
per test.

Routes are thin: parse request → call service → flash → redirect.
Business logic lives in services.py; query building in queries.py.
"""
from datetime import date

from flask import render_template, redirect, url_for, flash, request
from flask_login import login_required, current_user

from extensions import db
from core.decorators import permission_required
from core.audit import log_action, log_test_activity
from . import lab_bp
from . import queries as q
from . import services as svc


# ============================================================
# Guard
# ============================================================
def _deny(msg):
    """Return a redirect response if the user can't verify, else None."""
    if svc.can_verify(current_user):
        return None
    flash(msg, 'danger')
    return redirect(url_for('dashboard.index'))


def _attach_action_items(orders, actions=None):
    """Attach each order's tests that carry a Daily Ledger action
    (item.status set via the /orders/ expandable rows).

    Only real action keys count — legacy rows use status values like
    'completed' which are NOT Daily Ledger actions. `actions` optionally
    restricts which action keys are attached (per-worklist filtering).
    """
    from modules.orders.models import OrderItem
    from modules.orders.services import ITEM_ACTIONS

    keys = list(actions) if actions else list(ITEM_ACTIONS.keys())
    ids = [o.id for o in orders]
    if not ids:
        return
    rows = (OrderItem.query
            .filter(OrderItem.order_id.in_(ids),
                    OrderItem.status.in_(keys))
            .order_by(OrderItem.id)
            .all())
    by_order = {}
    for it in rows:
        by_order.setdefault(it.order_id, []).append(it)
    for o in orders:
        o.action_items = by_order.get(o.id, [])


# ============================================================
# VERIFY QUEUE
# ============================================================
@lab_bp.route('/verify')
@login_required
@permission_required('verify_results')
def verify_queue():
    """List orders with pending items awaiting pathologist verification."""
    denied = _deny('Only a pathologist or admin can access the verification queue.')
    if denied:
        return denied

    search = request.args.get('q', '').strip()
    today = date.today()
    default_from, default_to = q.default_date_range()

    date_from = q.parse_date(
        request.args.get('date_from', '').strip(), default_from)
    date_to = q.parse_date(
        request.args.get('date_to', '').strip(), default_to)

    items = q.get_verify_queue_items(search, date_from, date_to)
    orders = q.group_by_order(items)

    # Attach the pending items to each order so the template can expand them
    for order in orders:
        order.pending_items = [i for i in items if i.order_id == order.id]

    return render_template(
        'lab/verify.html',
        items=items,
        orders=orders,
        q=search,
        date_from=date_from.strftime('%Y-%m-%d'),
        date_to=date_to.strftime('%Y-%m-%d'),
        today=today.strftime('%Y-%m-%d'),
    )


# ============================================================
# BULK APPROVE
# ============================================================
@lab_bp.route('/verify/bulk-approve', methods=['POST'])
@login_required
@permission_required('verify_results')
def bulk_approve():
    """Verify one or more top-level items."""
    denied = _deny('Only a pathologist or admin can approve reports.')
    if denied:
        return denied

    item_ids = request.form.getlist('item_ids', type=int)
    if not item_ids:
        flash('No items selected.', 'warning')
        return redirect(url_for('lab.verify_queue'))

    items, skipped = q.load_items_for_action(item_ids, require_ready=True)
    labels = svc.approve_items(items, current_user)

    if labels:
        flash(f'Verified {len(labels)} test(s): {svc.label_list(labels)}', 'success')
    if skipped:
        flash(f'Skipped {skipped} item(s) that were not ready.', 'warning')

    return redirect(url_for('lab.verify_queue'))


# ============================================================
# SEND BACK (single)
# ============================================================
@lab_bp.route('/verify/send-back/<int:item_id>', methods=['POST'])
@login_required
@permission_required('verify_results')
def send_back_item(item_id):
    """Send a single top-level item back for correction."""
    denied = _deny('Not allowed.')
    if denied:
        return denied

    from modules.orders.models import OrderItem

    item = OrderItem.query.get_or_404(item_id)
    if item.is_child:
        flash('Cannot send back a panel child — send back the panel.', 'warning')
        return redirect(url_for('lab.verify_queue'))

    reason = (request.form.get('reason') or '').strip()
    if not reason:
        flash('Please provide a reason.', 'warning')
        return redirect(url_for('lab.verify_queue'))

    svc.send_back_items([item], reason, current_user, order_note_mode='single')
    db.session.commit()

    log_action(
        'correction', 'order_item', item.id,
        f'Sent back {svc.item_label(item)} for correction: {reason[:80]}'
    )
    flash(f'Sent back "{svc.item_label(item)}" for correction.', 'info')
    return redirect(url_for('lab.verify_queue'))


# ============================================================
# SEND BACK (bulk)
# ============================================================
@lab_bp.route('/verify/bulk-send-back', methods=['POST'])
@login_required
@permission_required('verify_results')
def bulk_send_back():
    """Send one or more top-level items back for correction."""
    denied = _deny('Not allowed.')
    if denied:
        return denied

    item_ids = request.form.getlist('item_ids', type=int)
    reason = (request.form.get('reason') or '').strip()

    if not item_ids:
        flash('No items selected.', 'warning')
        return redirect(url_for('lab.verify_queue'))
    if not reason:
        flash('Please provide a reason.', 'warning')
        return redirect(url_for('lab.verify_queue'))

    items, skipped = q.load_items_for_action(item_ids, require_ready=False)
    svc.send_back_items(items, reason, current_user, order_note_mode='bulk')

    labels = [svc.item_label(i) for i in items]
    if items:
        db.session.commit()
        log_action(
            'correction', 'order_item', 0,
            f'Bulk sent back {len(items)} item(s) for correction: {reason[:80]}'
        )
        flash(f'Sent back {len(labels)} test(s) for correction: '
              f'{svc.label_list(labels)}', 'info')
    if skipped:
        flash(f'Skipped {skipped} item(s) that were not eligible.', 'warning')
    if not items and not skipped:
        flash('Nothing was sent back.', 'warning')

    return redirect(url_for('lab.verify_queue'))

# ============================================================
# SAMPLE RECEIVING — orders pending collection
# ============================================================
@lab_bp.route('/receiving')
@login_required
@permission_required('receive_samples')
def receiving():
    """List orders awaiting sample collection.

    Order-level: status PENDING. Plus any order containing a test
    flagged on the Daily Ledger for (re)collection — sample_to_come.
    The other Daily Ledger actions (problem_in_sample / sample_repeat /
    patient_refused / test_delayed) are stay-in-place statuses and do
    NOT route here.
    """
    from modules.orders.models import Order, OrderStatus, OrderItem
    from modules.orders.services import ITEM_ACTIONS
    from modules.lab import queries as lab_q
    from sqlalchemy import or_, and_
    from datetime import timedelta as _td

    q = request.args.get('q', '').strip()
    today = date.today()
    default_from = today - _td(days=30)
    date_from = lab_q.parse_date(
        request.args.get('date_from', '').strip(), default_from)
    date_to = lab_q.parse_date(
        request.args.get('date_to', '').strip(), today)

    collection_actions = ('sample_to_come',)
    flagged = (db.session.query(OrderItem.order_id)
               .filter(OrderItem.status.in_(collection_actions)))
    in_range = and_(db.func.date(Order.created_at) >= date_from,
                    db.func.date(Order.created_at) <= date_to)
    query = (Order.query
             .filter(Order.status != OrderStatus.CANCELLED)
             .filter(or_(
                 # Explicitly flagged from Daily Ledger — always visible
                 Order.id.in_(flagged),
                 # Normal flow: recently registered orders only
                 and_(in_range, Order.status == OrderStatus.PENDING),
             )))
    if q:
        like = f'%{q}%'
        query = query.join(Order.patient).filter(or_(
            Order.order_code.ilike(like),
            Order.patient.has(full_name=q) if False else Order.order_code.ilike(like),
        ))
    orders = query.order_by(Order.created_at.desc()).all()
    _attach_action_items(orders, actions=collection_actions)

    return render_template('lab/receiving.html', orders=orders, q=q,
                           action_labels=ITEM_ACTIONS,
                           date_from=date_from.strftime('%Y-%m-%d'),
                           date_to=date_to.strftime('%Y-%m-%d'))


@lab_bp.route('/receiving/<int:order_id>/mark', methods=['POST'])
@login_required
@permission_required('receive_samples')
def mark_received(order_id):
    """Flip a PENDING order to COLLECTED and stamp sample_collected_at.

    Also handles Daily Ledger recollection flags: tests marked
    sample_to_come have their action consumed and are un-verified for
    rework, even on orders that are not PENDING (order status itself is
    untouched). Stay-in-place actions (problem_in_sample / sample_repeat /
    patient_refused) are never consumed here.
    """
    from modules.orders.models import Order, OrderStatus, OrderItem
    from datetime import datetime as _dt
    from extensions import db

    order = Order.query.get_or_404(order_id)
    was_pending = (order.status == OrderStatus.PENDING)
    collection_actions = ('sample_to_come',)
    flagged = OrderItem.query.filter(
        OrderItem.order_id == order.id,
        OrderItem.status.in_(collection_actions)).all()

    if order.status != OrderStatus.PENDING and not flagged:
        flash(f'Lab # {order.order_code} is not pending.', 'warning')
        return redirect(url_for('lab.receiving'))

    if order.status == OrderStatus.PENDING:
        order.status = OrderStatus.COLLECTED
    # The receive click IS the collection event — always stamp it
    # (overwrites the registration-time value, incl. recollections).
    order.sample_collected_at = _dt.utcnow()

    # Received tests enter the 'received' stage — they MUST pass through
    # /lab/in-process (TEST IN PROCESS click) before results entry.
    from modules.orders.services import RECEIVED_STAGE
    for it in flagged:
        it.status = RECEIVED_STAGE
        it.is_delayed = False
        it.verified_at = None
        it.verified_by_id = None

    # Per-test activity log — a pending order receives all its tests
    # EXCEPT stay-in-place holds; otherwise only flagged tests are logged.
    from modules.orders.services import HOLD_ACTIONS
    if was_pending:
        log_targets = [t for t in order.top_level_items
                       if t.status not in HOLD_ACTIONS]
    else:
        log_targets = flagged
    for it in log_targets:
        log_test_activity(it, 'Received Sample', user=current_user)

    db.session.commit()
    flash(f'Sample for Lab # {order.order_code} marked as received.', 'success')
    return redirect(url_for('lab.receiving'))


# ============================================================
# TEST IN PROCESS — samples collected, results not yet entered
# ============================================================
@lab_bp.route('/in-process')
@login_required
@permission_required('process_tests')
def in_process():
    """List orders where samples are received but results are pending.

    Order-level: status COLLECTED. Plus any order containing a test
    flagged on the Daily Ledger as in process — in_process, plus
    'received' tests waiting for their TEST IN PROCESS click.
    test_delayed and the other stay-in-place actions do NOT route here.
    """
    from modules.orders.models import Order, OrderStatus, OrderItem
    from modules.orders.services import ITEM_ACTIONS
    from modules.lab import queries as lab_q
    from sqlalchemy import or_, and_

    q = request.args.get('q', '').strip()
    from datetime import timedelta as _td
    today = date.today()
    default_from = today - _td(days=30)
    date_from = lab_q.parse_date(
        request.args.get('date_from', '').strip(), default_from)
    date_to = lab_q.parse_date(
        request.args.get('date_to', '').strip(), today)

    process_actions = ('in_process', 'received')
    flagged = (db.session.query(OrderItem.order_id)
               .filter(OrderItem.status.in_(process_actions)))
    in_range = and_(db.func.date(Order.created_at) >= date_from,
                    db.func.date(Order.created_at) <= date_to)
    query = (Order.query
             .filter(Order.status != OrderStatus.CANCELLED)
             .filter(or_(
                 # Explicitly flagged from Daily Ledger — always visible
                 Order.id.in_(flagged),
                 # Normal flow: recently collected orders only
                 and_(in_range, Order.status == OrderStatus.COLLECTED),
             )))
    if q:
        like = f'%{q}%'
        query = query.join(Order.patient).filter(
            (Order.order_code.ilike(like)) |
            (Order.patient.has(full_name=q) if False else Order.order_code.ilike(like))
        )
    orders = query.order_by(Order.created_at.desc()).all()
    _attach_action_items(orders, actions=process_actions)

    from modules.orders.services import ITEM_ACTIONS as _IA
    action_labels = dict(_IA, received='Sample Received')

    return render_template('lab/in_process.html', orders=orders, q=q,
                           action_labels=action_labels,
                           date_from=date_from.strftime('%Y-%m-%d'),
                           date_to=date_to.strftime('%Y-%m-%d'))


# ============================================================
# START TEST — COLLECTED -> IN_PROCESS
# ============================================================
@lab_bp.route('/in-process/<int:order_id>/start', methods=['POST'])
@login_required
@permission_required('process_tests')
def start_test(order_id):
    """Move an order from SAMPLE RECEIVED to TEST IN PROCESS."""
    from modules.orders.models import Order, OrderStatus
    from extensions import db

    order = Order.query.get_or_404(order_id)
    from modules.orders.models import OrderItem
    was_collected = (order.status == OrderStatus.COLLECTED)

    # Orders can appear here two ways: normal flow (status COLLECTED)
    # or Daily Ledger test actions (in_process / received).
    has_flagged = OrderItem.query.filter(
        OrderItem.order_id == order.id,
        OrderItem.status.in_(('in_process', 'received'))).first() is not None

    if order.status == OrderStatus.COLLECTED:
        order.status = OrderStatus.IN_PROCESS
        db.session.commit()
        flash(f'Order {order.order_code} moved to Test In Process.', 'success')
    elif not has_flagged:
        flash(f'Order {order.order_code} cannot be started.', 'warning')
        return redirect(url_for('lab.in_process'))

    # A flagged test on a finished/approved order is rework — clear its
    # verification so it re-enters the results/verify pipeline, and consume
    # the in-process action so the test leaves the /lab/in-process worklist
    # (it now belongs to result entry).
    flagged_items = OrderItem.query.filter(
        OrderItem.order_id == order.id,
        OrderItem.status.in_(('in_process', 'received'))).all()
    for it in flagged_items:
        it.status = 'result_entry'
        if it.verified_at is not None:
            it.verified_at = None
            it.verified_by_id = None

    # Per-test activity log — a collected order starts all its tests
    # EXCEPT stay-in-place holds; a flagged order starts only flagged tests.
    from modules.orders.services import HOLD_ACTIONS
    if was_collected:
        log_targets = [t for t in order.top_level_items
                       if t.status not in HOLD_ACTIONS]
    else:
        log_targets = flagged_items
    for it in log_targets:
        log_test_activity(it, 'Test In Process', user=current_user)

    if flagged_items or was_collected:
        db.session.commit()

    # Advance straight to result entry for the tests that need work.
    return redirect(url_for('results.enter', order_id=order.id))
