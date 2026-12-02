"""Per-item discount resolution.

An order has one global discount entered by staff (percent or amount).
But some tests (e.g. outsourced / partner-lab tests) have a hard cap on
how much discount they can carry - see Test.max_discount_percent.

This module computes, per OrderItem, what discount actually applies.

Rules:
  - If the test has max_discount_percent set:
      applied_pct = min(global_pct, test.max_discount_percent)
      source      = 'capped'
  - Else:
      applied_pct = global_pct
      source      = 'global'
  - If global discount is a fixed amount (not percent), we prorate it
    across all billable items proportionally to their price.

NOTE: 'discount_source' is INTERNAL ONLY. It must never be printed on
patient-facing output (bill, receipt, PDF invoice).
"""
from decimal import Decimal, ROUND_HALF_UP


def _money(v):
    return float(Decimal(str(v)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def apply_discounts(order):
    """Populate each top-level OrderItem with its applied discount.

    Call this after all items exist and after order.discount_* is set,
    but before order.recompute_total().

    Returns the total discount amount (float).
    """
    items = [i for i in order.items if i.parent_item_id is None]
    if not items:
        for i in order.items:
            i.applied_discount_pct = 0.0
            i.applied_discount_amount = 0.0
            i.discount_source = 'none'
        return 0.0

    total_subtotal = sum((i.price or 0.0) for i in items) or 0.0

    # Per-item discount ceiling in rupees (None = uncapped => 100% of price)
    def _cap_amount(i):
        if i.test and getattr(i.test, 'max_discount_percent', None) is not None:
            return (i.price or 0.0) * min(float(i.test.max_discount_percent), 100.0) / 100.0
        return None

    if order.discount_type == 'percent':
        # ---- Percent mode: per-test caps, effectivePct = min(global_pct, cap) ----
        global_pct = max(0.0, min(100.0, order.discount_percent or 0.0))
        total_discount = 0.0
        for i in items:
            cap_pct = None
            if i.test and getattr(i.test, 'max_discount_percent', None) is not None:
                cap_pct = float(i.test.max_discount_percent)

            if cap_pct is not None:
                applied_pct = min(global_pct, cap_pct)
                source = 'capped' if applied_pct < global_pct else 'global'
            else:
                applied_pct = global_pct
                source = 'global'

            amt = _money((i.price or 0.0) * applied_pct / 100.0)
            i.applied_discount_pct = applied_pct
            i.applied_discount_amount = amt
            i.discount_source = source
            total_discount += amt
        return _money(total_discount)

    # ---- Amount mode: absolute rupee discount, capped per test ----
    # Frontend clamps the entered amount to the basket's max allowable
    # discount, then the backend allocates that exact total across items
    # proportionally to price, respecting each item's cap (water-filling:
    # capped items are fixed at their ceiling, the remainder flows to
    # uncapped/headroom items).
    fixed_amt = max(0.0, order.discount_amount or 0.0)
    if fixed_amt <= 0 or total_subtotal <= 0:
        for i in items:
            i.applied_discount_pct = 0.0
            i.applied_discount_amount = 0.0
            i.discount_source = 'none'
        return 0.0

    caps = {i.id: _cap_amount(i) for i in items}
    max_allowed = sum(c if c is not None else (i.price or 0.0) for i, c in
                      ((i, caps[i.id]) for i in items))
    target = min(fixed_amt, max_allowed)

    # Iteratively fix capped items at their ceiling and redistribute.
    alloc = {i.id: 0.0 for i in items}
    headroom = dict(caps)  # None stays None (uncapped)
    remaining = target
    active = list(items)
    while remaining > 0.004 and active:
        tot_price = sum((i.price or 0.0) for i in active)
        if tot_price <= 0:
            break
        # Find items whose proportional share would exceed their headroom
        overflow = []
        for i in active:
            share = remaining * (i.price or 0.0) / tot_price
            hr = headroom[i.id]
            if hr is not None and share > hr + 1e-9:
                overflow.append(i)
        if not overflow:
            for i in active:
                alloc[i.id] += remaining * (i.price or 0.0) / tot_price
            remaining = 0.0
            break
        for i in overflow:
            hr = headroom[i.id]
            share = remaining * (i.price or 0.0) / tot_price
            give = min(share, hr)
            alloc[i.id] += give
            headroom[i.id] = hr - give
            remaining -= give
            active.remove(i)

    # Round per item, then push any rounding residual onto the largest
    # uncapped (or largest-headroom) item so the total matches exactly.
    rounded = {i.id: _money(alloc[i.id]) for i in items}
    residual = _money(target) - _money(sum(rounded.values()))
    if abs(residual) > 0.0001:
        # prefer an uncapped item, else the item with most headroom left
        def _headroom_left(i):
            hr = caps[i.id]
            if hr is None:
                return float('inf')
            return hr - rounded[i.id]
        donor = max(items, key=lambda i: (_headroom_left(i), i.price or 0))
        rounded[donor.id] = _money(rounded[donor.id] + residual)

    total_discount = 0.0
    for i in items:
        amt = rounded[i.id]
        price = i.price or 0.0
        cap = caps[i.id]
        i.applied_discount_amount = amt
        i.applied_discount_pct = (amt / price * 100.0) if price else 0.0
        # 'capped' when the item's ceiling was the binding constraint
        i.discount_source = 'capped' if (cap is not None and amt >= cap - 0.005) else 'global'
        total_discount += amt
    return _money(total_discount)