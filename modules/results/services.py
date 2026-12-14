import re
"""Business logic for results entry.

No HTTP, no flash, no redirect. Pure domain operations.
"""
from datetime import datetime

from extensions import db
from core.audit import log_action, log_test_activity
from modules.orders.models import Order, OrderItem, OrderStatus


# ============================================================
# Save results for an order
# ============================================================
def save_order_results(order, form, user):
    """Apply submitted form values to order items.

    Behavior:
      - Saves every result_value_{item_id} and result_notes_{item_id}.
      - Clears per-item correction flags for anything now having a value.
      - If the order was APPROVED and any value changed → reset to COMPLETED
        and clear per-item verification. Returns ('reset', None).
      - If the order was CORRECTION and nothing still needs correction →
        clears order-level correction fields and moves to COMPLETED.
      - Auto-completes when all results are in.

    Returns a tuple (mode, payload):
      ('reset',    order)  — approval was reset (route should redirect to view)
      ('saved',    order)  — normal save
      ('nochange', order)  — nothing changed, still committed
    """
    was_approved = (order.status == OrderStatus.APPROVED)
    was_correction = (order.status == OrderStatus.CORRECTION)
    old_values = {i.id: i.result_value for i in order.items}
    entered_items = []

    # --- 1. Apply submitted values ---
    from modules.orders.services import RESULTS_EXCLUDED
    for item in order.items:
        # Stay-in-place holds and received-not-started tests are never
        # written by result entry.
        if item.status in RESULTS_EXCLUDED:
            continue
        key_v = f'result_value_{item.id}'
        key_n = f'result_notes_{item.id}'
        # SKIP items not present in the form ? prevents wiping previously-saved values
        if key_v not in form:
            continue
        value = form.get(key_v, '').strip()
        notes = form.get(key_n, '').strip()
        item.result_value = value or None
        item.result_notes = notes or None
        entered_items.append(item)

    # --- 1b. Apply PCR extended fields (if any were in the form) ---
    _save_pcr_fields(form, order)
    _save_culture_fields(form, order)

    # --- 2. Detect changes ---
    something_changed = any(
        old_values.get(item.id) != item.result_value
        for item in order.items
    )

    # --- 3. Clear correction flags on items that now have a value ---
    for item in order.items:
        if item.correction_note and item.result_value:
            item.correction_note = None
            item.correction_at = None
            item.correction_by_id = None

    # --- 4. If approved and edited → reset approval, return 'reset' ---
    if was_approved and something_changed:
        order.status = OrderStatus.COMPLETED
        order.reported_at = None
        order.reported_by_id = None

        # Only un-verify the tests whose results actually changed —
        # approved sibling tests must keep their verification.
        changed_ids = {i.id for i in order.items
                       if old_values.get(i.id) != i.result_value}
        for top in order.top_level_items:
            if not top.is_verified:
                continue
            touched = (top.id in changed_ids or
                       any(c.id in changed_ids for c in top.children))
            if touched:
                top.verified_at = None
                top.verified_by_id = None

        for top in order.top_level_items:
            touched = (top.id in changed_ids or
                       any(c.id in changed_ids for c in top.children))
            if touched:
                log_test_activity(top, 'Conducted',
                                  comments=top.result_notes, user=user)

        db.session.commit()
        log_action(
            'result', 'order', order.id,
            f'Edited results of approved order {order.order_code} '
            f'— approval reset, re-approval required',
            extra={'status': order.status},
        )
        return 'reset', order

    # --- 5. If was in CORRECTION and nothing still needs it → clear state ---
    if was_correction:
        still = any(
            getattr(t, 'needs_correction', False)
            for t in order.top_level_items
        ) or any(
            getattr(c, 'needs_correction', False)
            for t in order.top_level_items
            for c in t.children
        )
        if not still:
            order.correction_note = None
            order.correction_at = None
            order.correction_by_id = None
            if order.status == OrderStatus.CORRECTION:
                order.status = OrderStatus.COMPLETED

    # --- 6. Auto-complete when all results are in ---
    if order.all_results_done and order.status != OrderStatus.COMPLETED:
        order.status = OrderStatus.COMPLETED

    # Stamp a reporting time if none exists yet (see save_item_result).
    if not order.reported_at:
        order.reported_at = datetime.utcnow()

    if something_changed:
        seen = set()
        for it in entered_items:
            top = it if it.parent_item_id is None else it.parent
            if top is not None and top.id not in seen:
                seen.add(top.id)
                log_test_activity(top, 'Conducted',
                                  comments=top.result_notes, user=user)

    db.session.commit()
    log_action(
        'result', 'order', order.id,
        f'Entered results for order {order.order_code}',
        extra={'status': order.status},
    )
    return 'saved', order


# ============================================================
# Clear one result
# ============================================================
def clear_result_value(item, user):
    """Clear a single OrderItem's result and notes.

    Also clears parent verification (if any) and resets an approved
    order to COMPLETED.

    Returns (order, was_approved).
    Raises ValueError with a user-facing message if item isn't editable.
    """
    order = item.order
    if not order:
        raise ValueError('Item does not belong to any order.')
    if order.status == OrderStatus.CANCELLED:
        raise ValueError('Cannot edit a cancelled order.')

    item.result_value = None
    item.result_notes = None

    # Clear per-item verification on the top-level item this belongs to
    top = item if item.parent_item_id is None else item.parent
    if top and top.is_verified:
        top.verified_at = None
        top.verified_by_id = None

    was_approved = (order.status == OrderStatus.APPROVED)
    if was_approved:
        order.status = OrderStatus.COMPLETED
        order.reported_at = None
        order.reported_by_id = None

    db.session.commit()

    log_action(
        'result', 'order_item', item.id,
        f'Cleared result for item {item.id} on order {order.order_code}',
        extra={'order_id': order.id},
    )
    return order, was_approved


# ============================================================
# Patient history
# ============================================================
def get_patient_orders(patient_id):
    """Return non-cancelled orders for a patient, newest first."""
    return (
        Order.query
        .filter(Order.patient_id == patient_id)
        .filter(Order.status != OrderStatus.CANCELLED)
        .order_by(Order.id.desc())
        .all()
    )

# ============================================================
# PCR-STYLE result save
# ============================================================
def save_pcr_result(item, form, user):
    """Upsert the extended PCR fields on Result for one OrderItem.

    Reads prefixed form keys written by results/_pcr_block.html:
      pcr_result_type_{item.id}, pcr_specimen_{item.id},
      pcr_result_value_{item.id}, pcr_viral_load_{item.id},
      pcr_no_of_repeat_{item.id}, pcr_notes_{item.id}
    Method/Suggestion/Interpretation/Comments come from the PCR
    Template page (PcrTemplate) and are not entered per result.
    """
    from .models import Result
    from datetime import datetime

    iid = item.id

    def _g(k):
        v = (form.get(k) or "").strip()
        return v or None

    r = Result.query.filter_by(order_item_id=iid).first()
    if r is None:
        r = Result(order_item_id=iid)
        db.session.add(r)

    r.result_type         = _g(f"pcr_result_type_{iid}")
    r.specimen            = _g(f"pcr_specimen_{iid}")
    r.value               = _g(f"pcr_result_value_{iid}") or (item.result_value or None)
    r.viral_load_type     = _g(f"pcr_viral_load_{iid}")
    r.no_of_repeat        = form.get(f"pcr_no_of_repeat_{iid}", type=int)
    if f"pcr_notes_{iid}" in form:
        r.notes = _g(f"pcr_notes_{iid}")
    # Load the current per-test template to detect "unchanged" values.
    _tpl = None
    try:
        from modules.tests.models import PcrTemplate
        _tpl = PcrTemplate.query.filter_by(test_id=item.test_id).first()
    except Exception:
        _tpl = None

    def _differs(new_val, tpl_val):
        """True if the submitted value is different from the template."""
        if not new_val:
            return False
        if not tpl_val:
            return True
        # Normalize whitespace for comparison
        import re as _re
        norm = lambda s: _re.sub(r'\s+', ' ', (s or '')).strip()
        return norm(new_val) != norm(tpl_val)

    _m  = _g(f"pcr_method_html_{iid}")
    _s  = _g(f"pcr_suggestion_html_{iid}")
    _i  = _g(f"pcr_interpretation_html_{iid}")
    _cm = _g(f"pcr_comments_html_{iid}")

    r.method_html         = _m  if _differs(_m,  _tpl.methodology_html    if _tpl else None) else None
    r.suggestion_html     = _s  if _differs(_s,  _tpl.suggestion_html     if _tpl else None) else None
    r.interpretation_html = _i  if _differs(_i,  _tpl.interpretation_html if _tpl else None) else None
    r.comments_html       = _cm if _differs(_cm, _tpl.comments_html       if _tpl else None) else None
    r.entered_at          = datetime.utcnow()
    if user is not None:
        r.entered_by_id = getattr(user, "id", None)

    # Mirror the short value up to OrderItem so the rest of the app sees it
    item.result_value = r.value

    # Clear correction flag — the item has now been re-saved
    if item.correction_note:
        item.correction_note = None
        item.correction_at = None
        item.correction_by_id = None

    # If the order was in CORRECTION and nothing else needs correction,
    # flip it back to COMPLETED so it can be verified again.
    order = item.order
    if order and order.status == OrderStatus.CORRECTION:
        still_correction = any(
            getattr(t, 'correction_note', None) or
            any(getattr(c, 'correction_note', None) for c in (t.children or []))
            for t in order.top_level_items
        )
        if not still_correction:
            order.status = OrderStatus.COMPLETED
            order.correction_at = None
            order.correction_by_id = None
            order.correction_note = None

    top = item if item.parent_item_id is None else item.parent
    log_test_activity(top or item, 'Conducted', user=user)

    db.session.commit()
    return r

def _save_pcr_fields(form, order):
    """Collect any pcr_* fields for items in this order and save them."""
    from .models import Result
    from datetime import datetime

    for item in order.top_level_items:
        prefix = f"pcr_result_type_{item.id}"
        if prefix not in form:
            continue
        r = Result.query.filter_by(order_item_id=item.id).first()
        if r is None:
            r = Result(order_item_id=item.id)
            db.session.add(r)

        r.result_type         = (form.get(f"pcr_result_type_{item.id}") or "").strip() or None
        _pcr_val              = (form.get(f"pcr_result_value_{item.id}") or "").strip() or None
        if _pcr_val:
            r.value = _pcr_val
            item.result_value = _pcr_val
        r.specimen            = (form.get(f"pcr_specimen_{item.id}") or "").strip() or None
        r.viral_load_type     = (form.get(f"pcr_viral_load_{item.id}") or "").strip() or None
        r.no_of_repeat        = form.get(f"pcr_no_of_repeat_{item.id}", type=int)
        r.method_html         = (form.get(f"pcr_method_html_{item.id}") or "").strip() or None
        r.suggestion_html     = (form.get(f"pcr_suggestion_html_{item.id}") or "").strip() or None
        r.interpretation_html = (form.get(f"pcr_interpretation_html_{item.id}") or "").strip() or None
        r.comments_html       = (form.get(f"pcr_comments_html_{item.id}") or "").strip() or None
        r.entered_at = datetime.utcnow()

def _save_culture_fields(form, order):
    """Save microscopy rows + culture organism + antibiotic results."""
    for item in order.top_level_items:
        fmt = (item.test.result_format or '').lower()

        if fmt in ('culture', 'culture_sensitivity'):
            org_key = f"culture_organism_{item.id}"
            if org_key in form:
                # stash organism in item.result_notes (append-only)
                org = form.get(org_key, '').strip()
                abx_rows = []
                for k in form:
                    if k.startswith(f"culture_abx_{item.id}_"):
                        v = form.get(k, '').strip()
                        if v:
                            abx_rows.append(f"{k.rsplit('_',1)[-1]}:{v}")
                combined = f"Organism: {org}" if org else ''
                if abx_rows:
                    combined += "\n" + " | ".join(abx_rows)
                item.result_notes = combined or item.result_notes

# ============================================================
# PER-TEST save (used by /results/item/<id>)
# ============================================================
def _set_repeat_count(order_item, raw):
    """Persist the Test Repeat count on the item's Result row."""
    from .models import Result
    try:
        n = int(str(raw if raw is not None else '').strip() or '0')
    except (TypeError, ValueError):
        n = 0
    r = Result.query.filter_by(order_item_id=order_item.id).first()
    if r is None:
        if not n:
            return
        r = Result(order_item_id=order_item.id)
        db.session.add(r)
    r.no_of_repeat = n or None


def get_calc_defs(item):
    """Calculated-parameter definitions for the entry grid's Check Result.

    Returns [{'target','formula','readonly'}] where formula uses
    {Parameter Name} placeholders resolved from test_parameters rows
    belonging to the panel (or standalone) test and its children.
    Only formulas that reference other parameters ({id}) are returned.
    """
    import re
    from modules.tests.models import TestParameter

    if not item or not getattr(item, 'test', None):
        return []
    test_ids = {item.test_id}
    test_ids.update(c.test_id for c in (item.children or []) if c.test_id)
    test_ids.discard(None)
    if not test_ids:
        return []
    try:
        params = (TestParameter.query
                  .filter(TestParameter.test_id.in_(test_ids))
                  .filter(TestParameter.formula.isnot(None))
                  .filter(TestParameter.formula != '')
                  .all())
    except Exception:
        return []
    if not params:
        return []

    name_by_id = {p.id: (p.report_name or p.name or '') for p in params}
    ref_ids = set()
    for p in params:
        for m in re.findall(r'\{(\d+)\}', p.formula or ''):
            ref_ids.add(int(m))
    missing = [i for i in ref_ids if i not in name_by_id]
    if missing:
        try:
            for p in TestParameter.query.filter(TestParameter.id.in_(missing)).all():
                name_by_id[p.id] = (p.report_name or p.name or '')
        except Exception:
            pass

    defs = []
    for p in params:
        formula = (p.formula or '').strip()
        if '{' not in formula:
            continue
        target = (p.report_name or p.name or '').strip()
        if not target:
            continue
        expr = re.sub(
            r'\{(\d+)\}',
            lambda m: '{%s}' % (name_by_id.get(int(m.group(1))) or '0'),
            formula,
        )
        defs.append({
            'target': target,
            'formula': expr,
            'readonly': not bool(getattr(p, 'is_editable', True)),
        })
    return defs


def ensure_panel_children(item):
    """Add missing child OrderItems for the panel's current parameters.

    Order items snapshot the panel's parameters at registration time. When a
    panel's parameter list changes later (e.g. the panel's own "main test"
    row is added), existing orders would never show the new row. This lazily
    appends any parameter that has no child OrderItem yet — additive only:
    it never deletes, reorders, or touches children that already have results.
    Display order always follows the live PanelParameter.sort_order via
    sorted_children in the route, so reordering needs no data fix.
    """
    if item.is_child or not (item.test and item.test.is_panel):
        return
    from modules.tests.models import PanelParameter
    links = (PanelParameter.query
             .filter_by(panel_id=item.test_id)
             .order_by(PanelParameter.sort_order.asc(), PanelParameter.id.asc())
             .all())
    if not links:
        return
    existing = {c.test_id for c in item.children}
    next_sort = max([(c.sort_order or 0) for c in item.children] or [-1]) + 1
    added = False
    for link in links:
        if link.test_id in existing:
            continue
        db.session.add(OrderItem(
            order_id=item.order_id,
            test_id=link.test_id,
            price=0.0,
            parent_item_id=item.id,
            sort_order=next_sort,
        ))
        next_sort += 1
        added = True
    if added:
        db.session.commit()


def save_item_result(item, form, user):
    """Save values for one OrderItem. If it's a panel, save each child
    and CLEAR the panel's own correction flag once children are re-filled.
    Also mirrors values into the Result table so PDF reports can read them."""
    from datetime import datetime
    from .models import Result

    now = datetime.utcnow()

    def _mirror_to_result(oi):
        """Create or update the Result row for this OrderItem so reports can render.

        For a panel (has_children), we also create a Result on the parent so
        the panel's report block can render, even if the parent itself has
        no result_value — children hold the real data.
        """
        has_children = bool(getattr(oi, 'children', None))
        children_have_values = has_children and any(
            c.result_value for c in oi.children
        )

        if not oi.result_value and not children_have_values:
            return

        r = Result.query.filter_by(order_item_id=oi.id).first()
        if r is None:
            r = Result(order_item_id=oi.id)
            db.session.add(r)
        r.value = oi.result_value or ('Completed' if children_have_values else None)
        r.result_value = oi.result_value or ('Completed' if children_have_values else None)
        r.entered_at = now
        if user is not None:
            r.entered_by_id = getattr(user, 'id', None)

        # Snapshot the resolved reference range so reports keep the
        # range that applied at entry time even if test settings or
        # patient demographics change later. Resolved LIVE (no item
        # snapshot) — this write IS the snapshot.
        try:
            from modules.tests.ranges import range_meta_for_order as _rmo
            _meta = _rmo(getattr(oi, 'test', None),
                         getattr(oi, 'order', None)) or {}
            r.reference_range = _meta.get('display') or _meta.get('text') or None
            r.ref_min = _meta.get('min')
            r.ref_max = _meta.get('max')
        except Exception:
            pass

    if item.has_children:
        any_saved = False
        for child in item.children:
            key = f'result_value_{child.id}'
            notes_key = f'result_notes_{child.id}'
            rep_key = f'repeat_{child.id}'
            if key not in form and notes_key not in form and rep_key not in form:
                continue
            if notes_key in form:
                child.result_notes = (form.get(notes_key) or '').strip() or None
            if rep_key in form:
                _set_repeat_count(child, form.get(rep_key))
            if key not in form:
                continue
            val = (form.get(key) or '').strip() or None
            if val is None:
                continue
            child.result_value = val
            child.correction_note = None
            child.correction_at = None
            child.correction_by_id = None
            any_saved = True

        # Clear parent correction flag when at least one child was re-saved
        if any_saved and item.correction_note:
            item.correction_note = None
            item.correction_at = None
            item.correction_by_id = None
    else:
        rep_key = f'repeat_{item.id}'
        if rep_key in form:
            _set_repeat_count(item, form.get(rep_key))
        key = f'result_value_{item.id}'
        if key in form:
            val = (form.get(key) or '').strip() or None
            item.result_value = val
            item.result_notes = (form.get(f'result_notes_{item.id}') or '').strip() or None
            if val:
                item.correction_note = None
                item.correction_at = None
                item.correction_by_id = None

    # Overall test-level remarks (footer field) -> Result.notes on the
    # parent order-item's Result row. Applies to panels and standalone tests.
    on_key = f'overall_notes_{item.id}'
    if on_key in form:
        r = Result.query.filter_by(order_item_id=item.id).first()
        if r is None:
            r = Result(order_item_id=item.id)
            db.session.add(r)
        r.notes = (form.get(on_key) or '').strip() or None

    # Mirror saved values into Result table so PDFs render them
    if item.has_children:
        for child in item.children:
            _mirror_to_result(child)
    else:
        _mirror_to_result(item)

    order = item.order
    if order.status == OrderStatus.APPROVED:
        order.status = OrderStatus.COMPLETED
        order.reported_at = None
        order.reported_by_id = None
        # Only un-verify the test that was actually edited — approved
        # sibling tests keep their verification.
        top = item if item.parent_item_id is None else item.parent
        if top is not None and top.is_verified:
            top.verified_at = None
            top.verified_by_id = None

    # If was CORRECTION and nothing needs correction anymore ? flip to COMPLETED
    still_correction = any(
        getattr(t, 'correction_note', None) or
        any(getattr(c, 'correction_note', None) for c in (t.children or []))
        for t in order.top_level_items
    )
    if order.status == OrderStatus.CORRECTION and not still_correction:
        order.status = OrderStatus.COMPLETED

    if order.all_results_done and order.status not in (OrderStatus.APPROVED, OrderStatus.CORRECTION):
        order.status = OrderStatus.COMPLETED

    # Stamp a reporting time if none exists yet, so report PDFs never
    # show 'Reporting Date: -' for orders saved before approval.
    if not order.reported_at:
        order.reported_at = now

    top = item if item.parent_item_id is None else item.parent
    log_test_activity(top or item, 'Conducted',
                      comments=(top or item).result_notes, user=user)

    db.session.commit()
    log_action('result', 'order_item', item.id,
               f'Result saved for {item.test.code} ({item.test.name})')
    return item

def save_histopath_fields(item, form, user):
    """Save histopathology / cytology fields on the item's Result."""
    from .models import Result
    from datetime import datetime

    r = Result.query.filter_by(order_item_id=item.id).first()
    if r is None:
        r = Result(order_item_id=item.id)
        db.session.add(r)

    r.biopsy_no              = (form.get('biopsy_no') or '').strip() or None
    r.clinical_history_html  = (form.get('clinical_history_html') or '').strip() or None
    r.histopath_specimen_html= (form.get('histopath_specimen_html') or '').strip() or None
    r.gross_html             = (form.get('gross_html') or '').strip() or None
    r.microscopic_html       = (form.get('microscopic_html') or '').strip() or None
    r.immuno_stains_html     = (form.get('immuno_stains_html') or '').strip() or None
    r.final_diagnosis_html   = (form.get('final_diagnosis_html') or '').strip() or None
    r.comments_html          = (form.get('comments_html') or '').strip() or None
    r.notes                  = (form.get('notes') or '').strip() or None
    if not r.value:
        r.value = 'Completed'
    r.entered_at = datetime.utcnow()
    if user is not None:
        r.entered_by_id = getattr(user, 'id', None)

    return r


def save_culture_fields(item, form, user):
    """Save all culture_* fields on the item's Result plus
    the CultureAntibiotic grid rows."""
    from .models import Result
    from core.models import CultureAntibiotic
    from datetime import datetime

    r = Result.query.filter_by(order_item_id=item.id).first()
    if r is None:
        r = Result(order_item_id=item.id)
        db.session.add(r)

    def _g(k):
        v = form.get(k)
        if v is None:
            return None
        v = str(v).strip()
        # treat literal "None" / "null" as empty
        if v.lower() in ('', 'none', 'null'):
            return None
        return v

    # Single-value fields
    r.culture_specimen      = _g(f'culture_specimen_{item.id}')
    r.culture_no_sensitive  = _g(f'culture_no_sensitive_{item.id}')
    r.culture_phage_name    = _g(f'culture_phage_name_{item.id}')
    r.culture_pus_only      = _g(f'culture_pus_only_{item.id}')
    r.culture_growth_1      = _g(f'culture_growth_1_{item.id}')
    r.culture_growth_2      = _g(f'culture_growth_2_{item.id}')
    r.culture_growth_3      = _g(f'culture_growth_3_{item.id}')
    r.culture_colony_1      = _g(f'culture_colony_1_{item.id}')
    r.culture_colony_2      = _g(f'culture_colony_2_{item.id}')
    r.culture_colony_3      = _g(f'culture_colony_3_{item.id}')
    r.culture_micro_text    = _g(f'culture_microscopy_text_{item.id}')
    r.culture_micro_note    = _g(f'culture_microscopy_note_{item.id}')
    r.culture_direct_text   = _g(f'culture_direct_text_{item.id}')
    r.culture_direct_note   = _g(f'culture_direct_note_{item.id}')
    r.culture_zn_text       = _g(f'culture_zn_text_{item.id}')
    r.culture_zn_note       = _g(f'culture_zn_note_{item.id}')
    r.culture_gram_text     = _g(f'culture_gram_text_{item.id}')
    r.culture_gram_note     = _g(f'culture_gram_note_{item.id}')
    r.culture_comments_dd   = _g(f'culture_comments_dd_{item.id}')
    r.culture_comments_txt  = _g(f'culture_comments_txt_{item.id}')

    # Bacteria ? multi-select
    bacteria_ids = form.getlist(f'culture_bacteria_{item.id}')
    r.culture_bacteria_ids = ','.join(bacteria_ids) if bacteria_ids else None

    r.entered_at = datetime.utcnow()
    if user is not None:
        r.entered_by_id = getattr(user, 'id', None)
    # Antibiotic grid
    ab_values = {}
    pat = re.compile(r"^ca_(mic_[123]|s_[123])_(\d+)_(\d+)$")
    for key in form:
        m = pat.match(key)
        if not m:
            continue
        field, item_part, ab_id = m.group(1), int(m.group(2)), int(m.group(3))
        if item_part != item.id:
            continue
        ab_values.setdefault(ab_id, {})[field] = (form.get(key) or "").strip() or None



    for ab_id, vals in ab_values.items():
        row = CultureAntibiotic.query.filter_by(
            order_item_id=item.id, antibiotic_id=ab_id).first()
        if row is None:
            row = CultureAntibiotic(order_item_id=item.id, antibiotic_id=ab_id)
            db.session.add(row)
        for k in ('mic_1','s_1','mic_2','s_2','mic_3','s_3'):
            setattr(row, k, vals.get(k))

    # also save the short "value" so the item counts as filled
    item.result_value = r.culture_specimen or 'Culture'
    db.session.commit()
    return r
