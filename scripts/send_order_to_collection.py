"""Send an order back to 'Sample To Come' (PENDING) after tests were added.

Background
----------
When new tests are added via Order Edit, the order must re-enter the
standard LIS workflow at the collection step:

    PENDING (Sample To Come) -> COLLECTED -> IN_PROCESS -> Result Entry

update_order_full() now does this automatically for future edits.
This script fixes orders that were edited BEFORE that fix — i.e. orders
that are past PENDING but have at least one top-level item with no
result yet (the newly added, uncollected test).

Safety rules
------------
- Only touches orders whose status is past PENDING
  (collected / in_process / completed / approved / correction).
- Skips orders where EVERY top-level item already has a result
  (nothing waiting for collection — nothing to fix).
- Never touches cancelled orders.
- Item-level data (results, verification) is NOT modified.

Usage
-----
    python scripts/send_order_to_collection.py              # dry run (default)
    python scripts/send_order_to_collection.py --apply      # actually update
    python scripts/send_order_to_collection.py --order 476  # single order
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import create_app
from extensions import db
from modules.orders.models import Order, OrderStatus

BEYOND_PENDING = [
    OrderStatus.COLLECTED,
    OrderStatus.IN_PROCESS,
    OrderStatus.COMPLETED,
    OrderStatus.APPROVED,
    OrderStatus.CORRECTION,
]


def candidates(order_id=None):
    query = Order.query.filter(Order.status.in_(BEYOND_PENDING))
    if order_id:
        query = query.filter(Order.id == order_id)
    out = []
    for order in query.order_by(Order.id).all():
        pending_items = [i for i in order.top_level_items if not i.has_result]
        if not pending_items:
            continue
        out.append((order, pending_items))
    return out


def main():
    apply = '--apply' in sys.argv
    order_id = None
    if '--order' in sys.argv:
        order_id = int(sys.argv[sys.argv.index('--order') + 1])

    app = create_app()
    with app.app_context():
        found = candidates(order_id)
        if not found:
            print('No orders need to be sent back to Sample To Come.')
            return
        print(f'Found {len(found)} order(s) to send back to PENDING:\n')
        for order, pending_items in found:
            names = ', '.join(
                (i.test.name if i.test else f'item {i.id}')[:40]
                for i in pending_items
            )
            print(f'  order {order.id:4d}  {order.order_code:10s}  '
                  f'status={order.status:12s}  unresulted: {names}')
        if not apply:
            print('\nDry run — re-run with --apply to update these orders.')
            return
        for order, _items in found:
            order.status = OrderStatus.PENDING
            order.reported_at = None
            order.reported_by_id = None
        db.session.commit()
        print(f'\nUpdated {len(found)} order(s) -> status = pending '
              f'(Sample To Come).')


if __name__ == '__main__':
    main()
