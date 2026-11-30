"""Remove phantom top-level OrderItems created by the Order Edit bug.

Background
----------
The old edit-order form submitted OrderItem.id values for existing rows and
Test.id values for newly added tests in the SAME `test_ids` field.
update_order() then ran Test.query.get(<OrderItem.id>) for every kept row,
turning unrelated tests into free billable line items (price 0, no results)
— e.g. '**First Day', 'PCT', 'MPV', 'Crystals', 'BCR-ABL by PCR'.

Those rows are junk: they can never receive results, they pollute the
Patient Bill / view pages, and they keep order.all_results_done False so
the order can never complete or be approved.

Detection rule (verified against the live DB — yields exactly the corrupt
set, no legitimate rows):
    top-level OrderItem (parent_item_id IS NULL)
    AND price == 0
    AND empty result_value / result_notes
    AND the test is NOT a panel (is_panel = False)

Rows matching that rule are flagged PARAM when the test is a '**'-prefixed
marker or a PanelParameter member, for information only.

Usage
-----
    python scripts/cleanup_phantom_order_items.py          # dry run (default)
    python scripts/cleanup_phantom_order_items.py --apply  # actually delete
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import create_app
from extensions import db
from modules.orders.models import OrderItem
from modules.tests.models import Test, PanelParameter


def find_phantom_items():
    panel_param_test_ids = {r.test_id for r in PanelParameter.query.all()}
    rows = (OrderItem.query
            .join(Test, OrderItem.test_id == Test.id)
            .filter(OrderItem.parent_item_id.is_(None))
            .filter(OrderItem.price == 0)
            .filter(Test.is_panel == False)  # noqa: E712
            .all())
    out = []
    for it in rows:
        t = it.test
        if not t:
            continue
        if (it.result_value or '').strip() or (it.result_notes or '').strip():
            continue
        out.append((it, t))
    return out, panel_param_test_ids


def main():
    apply = '--apply' in sys.argv
    app = create_app()
    with app.app_context():
        found, panel_param_test_ids = find_phantom_items()
        if not found:
            print('No phantom order items found.')
            return
        print(f'Found {len(found)} phantom top-level order item(s):\n')
        for it, t in found:
            name = (t.name or '').strip()
            flag = 'PARAM' if name.startswith('**') or t.id in panel_param_test_ids else 'FREE?'
            print(f'  [{flag}] order_item {it.id:5d}  order {it.order_id:4d}  '
                  f'test {t.id:5d}  {t.name!r}  price={it.price}')
        if not apply:
            print('\nDry run — re-run with --apply to delete these rows.')
            return
        for it, _t in found:
            db.session.delete(it)
        db.session.commit()
        print(f'\nDeleted {len(found)} phantom order item(s).')


if __name__ == '__main__':
    main()
