"""Tests for the reconciliation engine: matching and every flag type."""

import tempfile
import unittest
from pathlib import Path

from payout_reconciler.config import effective_config
from payout_reconciler.importers import import_csv
from payout_reconciler.models import Order, Payout
from payout_reconciler.reconcile import reconcile
from payout_reconciler.store import Store

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"


def load_demo_store(testcase):
    """A store holding the full demo dataset, plus its config."""
    tmp = tempfile.TemporaryDirectory()
    testcase.addCleanup(tmp.cleanup)
    store = Store(Path(tmp.name) / "store.json")
    config = effective_config(store)
    for name, marketplace in (
            ("ebay-payouts.csv", "ebay"), ("etsy-payments.csv", "etsy"),
            ("amazon-settlement.csv", "amazon"),
            ("facebook-payouts.csv", "facebook")):
        result = import_csv(EXAMPLES / name, marketplace=marketplace,
                            fee_tables=config.get("fee_tables"))
        store.add_import(result.orders, result.payouts, name)
    store.save()
    return store, effective_config(store)


class TestDemoReconciliation(unittest.TestCase):
    def setUp(self):
        self.store, self.config = load_demo_store(self)

    def test_summary_totals(self):
        rec = reconcile(self.store, self.config)
        summary = rec.summary
        self.assertEqual(summary["total_orders"], 30)
        self.assertEqual(summary["total_payouts"], 29)
        self.assertEqual(summary["total_gross_cents"], 311649)
        self.assertEqual(summary["total_fees_cents"], 41169)
        self.assertEqual(summary["total_shipping_cents"], 16240)
        self.assertEqual(summary["total_payouts_cents"], 228285)
        self.assertEqual(summary["total_expected_net_cents"], 254620)

    def test_discrepancy_counts(self):
        rec = reconcile(self.store, self.config)
        self.assertEqual(rec.summary["total_discrepancies"], 7)
        self.assertEqual(rec.count("unmatched_order"), 2)
        self.assertEqual(rec.count("short_payment"), 1)
        self.assertEqual(rec.count("fee_mismatch"), 1)
        self.assertEqual(rec.count("duplicate_payout"), 1)
        self.assertEqual(rec.count("late_payout"), 1)
        self.assertEqual(rec.count("unmatched_payout"), 1)

    def test_unpaid_orders_flagged(self):
        rec = reconcile(self.store, self.config)
        refs = {d.ref for d in rec.by_kind("unmatched_order")}
        self.assertEqual(refs, {"EB-1012", "ET-2008"})
        statuses = {r.order.order_id: r.status for r in rec.order_results}
        self.assertEqual(statuses["EB-1012"], "awaiting_payout")
        self.assertEqual(statuses["ET-2008"], "awaiting_payout")

    def test_short_payment_amount(self):
        rec = reconcile(self.store, self.config)
        short = rec.by_kind("short_payment")[0]
        self.assertEqual(short.ref, "ET-2005")
        self.assertEqual(short.amount_cents, 500)  # $5.00 short
        self.assertEqual(short.severity, "critical")

    def test_fee_mismatch_amount(self):
        rec = reconcile(self.store, self.config)
        mismatch = rec.by_kind("fee_mismatch")[0]
        self.assertEqual(mismatch.ref, "ET-2007")
        self.assertEqual(mismatch.amount_cents, 380)  # $3.80 overcharged

    def test_duplicate_payout(self):
        rec = reconcile(self.store, self.config)
        dup = rec.by_kind("duplicate_payout")[0]
        self.assertEqual(dup.ref, "EB-PAY-1009")
        self.assertEqual(dup.amount_cents, 7486)
        self.assertEqual(dup.severity, "critical")

    def test_late_payout(self):
        rec = reconcile(self.store, self.config)
        late = rec.by_kind("late_payout")[0]
        self.assertEqual(late.ref, "EB-1011")
        self.assertIn("18 days", late.message)

    def test_unmatched_payout(self):
        rec = reconcile(self.store, self.config)
        unmatched = rec.by_kind("unmatched_payout")[0]
        self.assertEqual(unmatched.ref, "AM-SET-3999")
        self.assertEqual(unmatched.amount_cents, 1825)

    def test_matched_orders_count(self):
        rec = reconcile(self.store, self.config)
        self.assertEqual(rec.summary["matched_orders"], 27)
        self.assertEqual(rec.summary["partially_paid_orders"], 1)
        self.assertEqual(rec.summary["awaiting_payout_orders"], 2)

    def test_total_shortfall(self):
        rec = reconcile(self.store, self.config)
        self.assertEqual(rec.summary["total_shortfall_cents"], 500)


class TestMatchingFallback(unittest.TestCase):
    def _store_with(self, orders, payouts):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = Store(Path(tmp.name) / "store.json")
        store.replace_all(orders, payouts)
        store.save()
        return store, effective_config(store)

    def test_amount_and_date_fallback_matches(self):
        # No payout reference on the order, but a payout for the exact
        # expected net ($86.45) arrived 3 days after the sale.
        order = Order(order_id="EB-X1", marketplace="ebay",
                      order_date="2026-11-02", gross_cents=10000,
                      fees_cents=1355, shipping_cents=0,
                      expected_net_cents=8645)
        payout = Payout(payout_id="PAY-X", marketplace="ebay",
                        payout_date="2026-11-05", amount_cents=8645)
        store, config = self._store_with([order], [payout])
        rec = reconcile(store, config)
        result = rec.order_results[0]
        self.assertEqual(result.status, "paid")
        # The store round-trips objects through dicts, so check the
        # reconciled copy, not the original object passed in.
        self.assertEqual(result.order.matched_via, "amount_date")
        self.assertEqual(rec.count("unmatched_order"), 0)

    def test_fallback_rejects_wrong_amount(self):
        order = Order(order_id="EB-X1", marketplace="ebay",
                      order_date="2026-11-02", gross_cents=10000,
                      fees_cents=1355, expected_net_cents=8645)
        payout = Payout(payout_id="PAY-X", marketplace="ebay",
                        payout_date="2026-11-05", amount_cents=8000)
        store, config = self._store_with([order], [payout])
        rec = reconcile(store, config)
        self.assertEqual(rec.order_results[0].status, "awaiting_payout")
        self.assertEqual(rec.count("unmatched_order"), 1)
        self.assertEqual(rec.count("unmatched_payout"), 1)

    def test_refunded_order_is_not_unmatched(self):
        order = Order(order_id="EB-R1", marketplace="ebay",
                      order_date="2026-11-02", gross_cents=10000,
                      fees_cents=1355, refunded_cents=10000,
                      expected_net_cents=8645)
        store, config = self._store_with([order], [])
        rec = reconcile(store, config)
        self.assertEqual(rec.order_results[0].status, "refunded")
        self.assertEqual(rec.count("unmatched_order"), 0)

    def test_overpayment_is_info(self):
        order = Order(order_id="EB-O1", marketplace="ebay",
                      order_date="2026-11-02", gross_cents=10000,
                      fees_cents=1355, payout_id="PAY-O",
                      payout_date="2026-11-05", paid_cents=9000,
                      expected_net_cents=8645)
        payout = Payout(payout_id="PAY-O", marketplace="ebay",
                        payout_date="2026-11-05", amount_cents=9000)
        store, config = self._store_with([order], [payout])
        rec = reconcile(store, config)
        over = rec.by_kind("overpayment")
        self.assertEqual(len(over), 1)
        self.assertEqual(over[0].severity, "info")
        self.assertEqual(over[0].amount_cents, 355)


class TestThresholds(unittest.TestCase):
    def _reconcile_with(self, order, payout, config_overrides):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = Store(Path(tmp.name) / "store.json")
        store.replace_all([order], [payout] if payout else [])
        config = effective_config(store)
        config.update(config_overrides)
        return reconcile(store, config)

    def test_fee_diff_within_threshold_not_flagged(self):
        # $1.00 over the expected fee == threshold: not a mismatch.
        order = Order(order_id="EB-T1", marketplace="ebay",
                      order_date="2026-11-02", gross_cents=10000,
                      fees_cents=1455, payout_id="PAY-T",
                      payout_date="2026-11-05", paid_cents=8545,
                      expected_net_cents=8645)
        payout = Payout(payout_id="PAY-T", marketplace="ebay",
                        payout_date="2026-11-05", amount_cents=8545)
        rec = self._reconcile_with(order, payout, {})
        self.assertEqual(rec.count("fee_mismatch"), 0)

    def test_fee_diff_above_threshold_flagged(self):
        order = Order(order_id="EB-T1", marketplace="ebay",
                      order_date="2026-11-02", gross_cents=10000,
                      fees_cents=1456, payout_id="PAY-T",
                      payout_date="2026-11-05", paid_cents=8544,
                      expected_net_cents=8645)
        payout = Payout(payout_id="PAY-T", marketplace="ebay",
                        payout_date="2026-11-05", amount_cents=8544)
        rec = self._reconcile_with(order, payout, {})
        self.assertEqual(rec.count("fee_mismatch"), 1)

    def test_late_threshold_is_configurable(self):
        order = Order(order_id="EB-T1", marketplace="ebay",
                      order_date="2026-11-02", gross_cents=10000,
                      fees_cents=1355, payout_id="PAY-T",
                      payout_date="2026-11-20", paid_cents=8645,
                      expected_net_cents=8645)
        payout = Payout(payout_id="PAY-T", marketplace="ebay",
                        payout_date="2026-11-20", amount_cents=8645)
        rec_default = self._reconcile_with(order, payout, {})
        self.assertEqual(rec_default.count("late_payout"), 1)
        rec_relaxed = self._reconcile_with(order, payout,
                                           {"late_payout_days": 30})
        self.assertEqual(rec_relaxed.count("late_payout"), 0)


if __name__ == "__main__":
    unittest.main()
