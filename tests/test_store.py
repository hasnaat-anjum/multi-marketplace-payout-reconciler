"""Tests for the store: atomic saves, .bak backup, dedup, history."""

import json
import tempfile
import unittest
from pathlib import Path

from payout_reconciler.models import Order, Payout
from payout_reconciler.store import Store


def _order(order_id="EB-1", marketplace="ebay"):
    return Order(order_id=order_id, marketplace=marketplace,
                 order_date="2026-11-02", gross_cents=12000,
                 fees_cents=1620, shipping_cents=800,
                 expected_net_cents=9580)


def _payout(payout_id="PAY-1", amount=9580):
    return Payout(payout_id=payout_id, marketplace="ebay",
                  payout_date="2026-11-05", amount_cents=amount)


class TestStoreRoundTrip(unittest.TestCase):
    def test_save_and_reload(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "store.json"
            store = Store(path)
            store.add_import([_order()], [_payout()], "test.csv")
            store.save()
            reloaded = Store(path)
            self.assertEqual(len(reloaded.orders), 1)
            self.assertEqual(reloaded.orders[0].order_id, "EB-1")
            self.assertEqual(len(reloaded.payouts), 1)

    def test_second_save_creates_bak(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "store.json"
            store = Store(path)
            store.add_import([_order()], [_payout()], "test.csv")
            store.save()
            store.add_import([_order("EB-2")], [_payout("PAY-2")], "t2.csv")
            store.save()
            backup = Path(str(path) + ".bak")
            self.assertTrue(backup.exists())
            backup_data = json.loads(backup.read_text())
            self.assertEqual(len(backup_data["orders"]), 1)

    def test_corrupt_file_falls_back_to_bak(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "store.json"
            store = Store(path)
            store.add_import([_order()], [_payout()], "test.csv")
            store.save()
            store.add_import([_order("EB-2")], [_payout("PAY-2")], "t2.csv")
            store.save()
            path.write_text("{not valid json", encoding="utf-8")
            recovered = Store(path)
            self.assertEqual(len(recovered.orders), 1)
            self.assertEqual(recovered.orders[0].order_id, "EB-1")


class TestStoreDedup(unittest.TestCase):
    def test_order_dedup_on_reimport(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "store.json")
            first = store.add_import([_order()], [_payout()], "a.csv")
            second = store.add_import([_order()], [_payout()], "a.csv")
            self.assertEqual(first["added_orders"], 1)
            self.assertEqual(second["added_orders"], 0)
            self.assertEqual(second["skipped_orders"], 1)
            self.assertEqual(second["added_payouts"], 0)
            self.assertEqual(len(store.orders), 1)

    def test_same_payout_id_different_amount_is_new(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "store.json")
            store.add_import([], [_payout("PAY-1", 9580)], "a.csv")
            result = store.add_import([], [_payout("PAY-1", 5000)], "b.csv")
            self.assertEqual(result["added_payouts"], 1)


class TestImportHistory(unittest.TestCase):
    def test_history_records_imports(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "store.json")
            store.add_import([_order()], [_payout()], "a.csv",
                             errors=["line 5: bad row"])
            store.save()
            history = Store(Path(tmp) / "store.json").data["imports"]
            self.assertEqual(len(history), 1)
            self.assertEqual(history[0]["file"], "a.csv")
            self.assertEqual(history[0]["added_orders"], 1)
            self.assertEqual(history[0]["errors"], ["line 5: bad row"])
            self.assertIn("date", history[0])


class TestUpdateStatuses(unittest.TestCase):
    def test_statuses_written_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "store.json"
            store = Store(path)
            store.add_import([_order()], [_payout()], "a.csv")
            store.save()
            order = store.orders[0]
            order.status = "paid"
            payout = store.payouts[0]
            payout.status = "matched"
            store.update_statuses([order], [payout])
            store.save()
            reloaded = Store(path)
            self.assertEqual(reloaded.orders[0].status, "paid")
            self.assertEqual(reloaded.payouts[0].status, "matched")


if __name__ == "__main__":
    unittest.main()
