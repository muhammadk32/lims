"""
Reports routes.

IMPORTANT: Cross-module imports are done INSIDE functions (lazy imports).
This prevents circular-import chains at startup.
"""
from flask import (
    render_template, send_file, abort, request, redirect, url_for, flash
)
from flask_login import login_required
from extensions import db
from sqlalchemy import func
from core.decorators import permission_required
from . import reports_bp


# ---------- Helpers ----------
def _get_order_or_404(order_id):
    from modules.orders.models import Order   # ← lazy
    o = Order.query.get(order_id)
    if not o:
        abort(404)
    return o


# ---------- Reports List ----------
@reports_bp.route('/')
@login_required
@permission_required('view_reports')
def index():
    """List one row per top-level test (approved or pending).

    Filters:
      ?status=approved (default) | pending | all
      ?q=       search lab # / patient name
      ?date_from / ?date_to   YYYY-MM-DD
      ?test=    test name/code filter
    """
    from modules.orders.models import Order, OrderItem, OrderStatus
    from modules.patients.models import Patient
    from datetime import datetime as _dt, date as _d
    from sqlalchemy import or_

    status      = request.args.get('status', 'approved').strip()
    q           = request.args.get('q', '').strip()
    phone       = request.args.get('phone', '').strip()
    test_q      = request.args.get('test', '').strip()
    today       = _d.today()
    month_start = today.replace(day=1)
    date_from_s = request.args.get('date_from', '').strip() or month_start.strftime('%Y-%m-%d')
    date_to_s   = request.args.get('date_to', '').strip() or today.strftime('%Y-%m-%d')

    try:    date_from = _dt.strptime(date_from_s, '%Y-%m-%d').date()
    except (ValueError, TypeError): date_from = today
    try:    date_to   = _dt.strptime(date_to_s,   '%Y-%m-%d').date()
    except (ValueError, TypeError): date_to   = today

    # Top-level items (no parent)
    query = (OrderItem.query
             .join(Order, OrderItem.order_id == Order.id)
             .filter(OrderItem.parent_item_id.is_(None))
             .filter(Order.status != OrderStatus.CANCELLED)
             .filter(func.date(Order.created_at) >= date_from)
             .filter(func.date(Order.created_at) <= date_to))

    if q or phone:
        query = query.join(Patient, Order.patient_id == Patient.id)
        if q:
            like = f'%{q}%'
            query = query.filter(or_(
                Order.order_code.ilike(like),
                Patient.full_name.ilike(like),
                Patient.patient_code.ilike(like),
            ))
        if phone:
            query = query.filter(Patient.phone.ilike(f'%{phone}%'))

    if test_q:
        from modules.tests.models import Test
        query = query.join(Test, OrderItem.test_id == Test.id)
        like = f'%{test_q}%'
        query = query.filter(or_(Test.name.ilike(like), Test.code.ilike(like)))

    items = query.order_by(OrderItem.id.desc()).all()

    # '**'-prefixed parameter/section markers are never reportable line items
    items = [i for i in items
             if i.test is not None and not (i.test.name or '').startswith('**')]

    # Filter by verify status
    if status == 'approved':
        items = [i for i in items if i.is_verified]
    elif status == 'pending':
        items = [i for i in items if not i.is_verified]
    # 'all' ? no filter

    from core.models import LabSettings
    lab_s = LabSettings.get()
    header_enabled = bool(getattr(lab_s, 'header_enabled', True)) if lab_s else True
    header_top_margin_mm = int(getattr(lab_s, 'header_top_margin_mm', 15) or 15) if lab_s else 15

    return render_template(
        'reports/list.html',
        items=items,
        header_enabled=header_enabled,
        header_top_margin_mm=header_top_margin_mm,
        status=status,
        q=q,
        phone=phone,
        test_q=test_q,
        date_from=date_from_s,
        date_to=date_to_s,
    )



@reports_bp.route('/order/<int:order_id>/preview')
@login_required
@permission_required('view_reports')
def preview(order_id):
    order = _get_order_or_404(order_id)

    from .pdf_generator import (                                          # ← lazy
        LAB_NAME, LAB_TAGLINE, LAB_ADDRESS, LAB_PHONE, LAB_EMAIL, LAB_WEBSITE
    )
    from modules.results.validators import check_result                   # ← lazy

    return render_template(
        'reports/preview.html',
        order=order,
        lab={
            'name': LAB_NAME,
            'tagline': LAB_TAGLINE,
            'address': LAB_ADDRESS,
            'phone': LAB_PHONE,
            'email': LAB_EMAIL,
            'website': LAB_WEBSITE,
        },
        check_result=check_result,
    )


# ---------- PDF Download ----------
@reports_bp.route('/order/<int:order_id>/pdf')
@login_required
@permission_required('view_reports')
def order_pdf(order_id):
    order = _get_order_or_404(order_id)

    # Balance-due NO LONGER blocks the report.
    # The PDF itself will show a banner (see pdf/generator.py).


    if not order.items:
        flash('Order has no tests — nothing to report.', 'warning')
        return redirect(url_for('orders.view_order', order_id=order.id))

    # If a single item is requested, use the new block-builder so it looks like batch
    item_id = request.args.get('item', type=int)
    if item_id is not None:
        from .pdf.generator import _build_report_buffer
        # Find the item
        chosen = [t for t in order.top_level_items if t.id == item_id]
        buffer = _build_report_buffer(order, items_override=chosen)
    else:
        from .pdf_generator import generate_report_pdf
        buffer = generate_report_pdf(order, item_id=None)

    from core.audit import log_test_activity
    if item_id is not None:
        _it = next((t for t in order.top_level_items if t.id == item_id), None)
        if _it is not None:
            log_test_activity(_it, 'Print')
    else:
        for _it in order.top_level_items:
            log_test_activity(_it, 'Print')

    filename = f'report_{order.order_code}.pdf'

    return send_file(
        buffer,
        as_attachment=True,
        download_name=filename,
        mimetype='application/pdf',
    )


# ---------- View PDF in browser ----------
@reports_bp.route('/order/<int:order_id>/view-pdf')
@login_required
@permission_required('view_reports')
def view_pdf(order_id):
    order = _get_order_or_404(order_id)

    # Block PDF when balance is due
    if order.balance_due > 0.01:
        return render_template(
            'reports/blocked.html',
            order=order,
            balance=order.balance_due,
        )
    item_id = request.args.get('item', type=int)

    # Balance-due no longer blocks the report (see pdf/generator.py)

    from .pdf_generator import generate_report_pdf   # ← lazy
    buffer = generate_report_pdf(order, item_id=item_id)

    from core.audit import log_test_activity
    if item_id is not None:
        _it = next((t for t in order.top_level_items if t.id == item_id), None)
        if _it is not None:
            log_test_activity(_it, 'Print')
    else:
        for _it in order.top_level_items:
            log_test_activity(_it, 'Print')

    return send_file(
        buffer,
        mimetype='application/pdf',
        download_name=f'report_{order.order_code}.pdf',
        as_attachment=False,
    )

# ============================================================
# Toggle global report header ON/OFF
# ============================================================
@reports_bp.route('/toggle-header', methods=['POST'])
@login_required
@permission_required('view_reports')
def toggle_header():
    from core.models import LabSettings
    from extensions import db
    from flask import flash, redirect, url_for, request as _rq

    s = LabSettings.get()
    if s is None:
        s = LabSettings()
        db.session.add(s)
    s.header_enabled = not bool(getattr(s, 'header_enabled', True))
    db.session.commit()
    state = 'ON' if s.header_enabled else 'OFF'
    flash(f'Report header is now {state} for all printed reports.', 'success')

    # Preserve current filter state
    qs = {}
    for k in ('status', 'q', 'phone', 'test', 'date_from', 'date_to'):
        v = _rq.form.get(k) or _rq.args.get(k)
        if v:
            qs[k] = v
    return redirect(url_for('reports.index', **qs))

@reports_bp.route('/set-header-margin', methods=['POST'])
@login_required
@permission_required('view_reports')
def set_header_margin():
    from core.models import LabSettings
    from extensions import db
    from flask import flash
    try:
        v = int(request.form.get('mm', '15'))
    except (TypeError, ValueError):
        v = 15
    v = max(0, min(v, 80))    # 0..80mm
    s = LabSettings.get()
    if s is None:
        s = LabSettings()
        db.session.add(s)
    s.header_top_margin_mm = v
    db.session.commit()
    flash(f'Top margin set to {v}mm for header-OFF reports.', 'success')
    return redirect(url_for('reports.index'))

# ============================================================
# Preview PDF (for pathologist review ? ignores balance due)
# ============================================================
@reports_bp.route('/order/<int:order_id>/preview-pdf')
@login_required
@permission_required('view_reports')
def preview_pdf(order_id):
    """Same as view_pdf but skips the balance-due block. Used by the
    verify queue for pre-approval review."""
    order = _get_order_or_404(order_id)
    item_id = request.args.get('item', type=int)

    from .pdf_generator import generate_report_pdf
    buffer = generate_report_pdf(order, item_id=item_id)

    resp = send_file(
        buffer,
        mimetype='application/pdf',
        download_name=f'preview_{order.order_code}.pdf',
        as_attachment=False,
    )
    resp.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate'
    return resp


@reports_bp.route('/outsourced')
@login_required
def outsourced():
    """Outsourced Lab Tests — daily/range report of tests sent to partner labs."""
    from modules.reports import queries as q
    from modules.laboratories.models import Laboratory
    from datetime import datetime as _dt, date as _d

    today = _d.today()
    month_start = today.replace(day=1)

    date_from_s = request.args.get('date_from', '').strip() or month_start.strftime('%Y-%m-%d')
    date_to_s   = request.args.get('date_to', '').strip() or today.strftime('%Y-%m-%d')
    lab_id_s    = request.args.get('lab_id', '').strip()
    status      = request.args.get('status', 'all').strip() or 'all'

    try:
        date_from = _dt.strptime(date_from_s, '%Y-%m-%d').date()
    except (ValueError, TypeError):
        date_from = month_start
    try:
        date_to = _dt.strptime(date_to_s, '%Y-%m-%d').date()
    except (ValueError, TypeError):
        date_to = today

    lab_id = None
    if lab_id_s:
        try:
            lab_id = int(lab_id_s)
        except (ValueError, TypeError):
            lab_id = None

    rows = q.outsourced_report(date_from, date_to, lab_id=lab_id, status=status)

    total_net = sum((r['net'] or 0.0) for r in rows)
    total_discount = sum((r['applied_discount_amt'] or 0.0) for r in rows)

    partner_labs = (Laboratory.query
                    .filter_by(is_partner_lab=True, is_active=True)
                    .order_by(Laboratory.name.asc())
                    .all())

    return render_template(
        'reports/outsourced.html',
        rows=rows,
        partner_labs=partner_labs,
        date_from=date_from_s,
        date_to=date_to_s,
        lab_id=lab_id_s,
        status=status,
        total_net=total_net,
        total_discount=total_discount,
        row_count=len(rows),
    )


@reports_bp.route('/pending-sheet')
@login_required
@permission_required('view_reports')
def pending_sheet():
    """Lab Pending Sheet — daily list of tests still not processed.

    ?date_from / ?date_to   YYYY-MM-DD (order creation date; blank = all)
    ?q=                     search lab # / patient name
    """
    from . import queries as q
    from datetime import datetime as _dt, date as _d

    q_str      = request.args.get('q', '').strip()
    today      = _d.today()
    date_from_s = request.args.get('date_from', '').strip() or today.strftime('%Y-%m-%d')
    date_to_s   = request.args.get('date_to', '').strip() or today.strftime('%Y-%m-%d')

    try:    date_from = _dt.strptime(date_from_s, '%Y-%m-%d').date()
    except (ValueError, TypeError): date_from = None
    try:    date_to   = _dt.strptime(date_to_s,   '%Y-%m-%d').date()
    except (ValueError, TypeError): date_to   = None

    rows, totals = q.pending_sheet(date_from, date_to, q_str)

    from modules.orders.services import ITEM_ACTIONS

    return render_template(
        'reports/pending_sheet.html',
        rows=rows,
        totals=totals,
        item_actions=ITEM_ACTIONS,
        q=q_str,
        date_from=date_from_s,
        date_to=date_to_s,
    )


@reports_bp.route('/print-batch')
@login_required
def print_batch():
    """One continuous PDF packing many reports onto shared pages.

    ?items=1,2,3          selected top-level item ids (any orders)
    ?mode=order|item      'order' = one report per patient (default),
                          'item'  = one report per selected test
    """
    ids = request.args.get('items', '')
    item_ids = [int(x) for x in ids.split(',') if x.strip().isdigit()]
    if not item_ids:
        abort(400, "No items selected")

    mode = request.args.get('mode', 'order').strip().lower()
    if mode not in ('order', 'item'):
        mode = 'order'

    from modules.orders.models import Order, OrderItem

    items = (OrderItem.query
             .filter(OrderItem.id.in_(item_ids))
             .order_by(OrderItem.id)
             .all())
    if not items:
        abort(404)

    order_items = []
    if mode == 'item':
        # one report block per selected test
        for it in items:
            o = Order.query.get(it.order_id)
            if o:
                order_items.append((o, [it]))
    else:
        # one report block per patient, containing all selected tests
        by_order = {}
        for it in items:
            by_order.setdefault(it.order_id, []).append(it)
        for oid, its in by_order.items():
            o = Order.query.get(oid)
            if not o:
                continue
            idset = {i.id for i in its}
            chosen = [t for t in o.top_level_items if t.id in idset]
            order_items.append((o, chosen or o.top_level_items))

    if not order_items:
        abort(404)

    from .pdf.generator import generate_batch_pdf
    buffer = generate_batch_pdf(order_items)
    first_code = order_items[0][0].order_code
    return send_file(
        buffer,
        mimetype='application/pdf',
        download_name=f'reports_{first_code}.pdf',
        as_attachment=False,
    )

