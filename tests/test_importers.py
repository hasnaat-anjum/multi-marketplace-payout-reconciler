"""Tests for the CSV importers: aliases, tolerance, dedup, detection."""

import tempfile
import unittest
from pathlib import Path

from payout_reconciler.config import effective_config
from payout_reconciler.importers import (detect_marketplace, import_csv,
                                         import_ebay)
from payout_reconciler.store import Store

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"


def _temp_store(testcase):
    tmp = tempfile.TemporaryDirectory()
    testcase.addCleanup(tmp.cleanup)
    return Store(Path(tmp.name) / "store.json"), tmp


class TestDemoFiles(unittest.TestCase):
    def test_ebay_file(self):
        result = import_csv(EXAMPLES / "ebay-payouts.csv")
        self.assertEqual(result.marketplace, "ebay")
        self.assertEqual(len(result.orders), 12)
        self.assertEqual(len(result.payouts), 11)  # EB-1012 was never paid
        self.assertEqual(result.skipped_rows, 0)
        first = result.orders[0]
        self.assertEqual(first.order_id, "EB-1001")
        self.assertEqual(first.gross_cents, 12000)
        self.assertEqual(first.fees_cents, 1620)
        self.assertEqual(first.expected_net_cents, 9580)
        self.assertEqual(first.paid_cents, 9580)

    def test_etsy_file(self):
        result = import_csv(EXAMPLES / "etsy-payments.csv")
        self.assertEqual(result.marketplace, "etsy")
        self.assertEqual(len(result.orders), 8)
        self.assertEqual(len(result.payouts), 7)
        mismatch = [o for o in result.orders if o.order_id == "ET-2007"][0]
        # Transaction 8.80 + processing 0.40 + listing 0.30 = $9.50.
        self.assertEqual(mismatch.fees_cents, 950)
        self.assertEqual(mismatch.expected_net_cents, 6880)

    def test_amazon_file(self):
        result = import_csv(EXAMPLES / "amazon-settlement.csv")
        self.assertEqual(result.marketplace, "amazon")
        self.assertEqual(len(result.orders), 6)
        # 6 settlements + 1 payout-only row (AM-SET-3999, no order).
        self.assertEqual(len(result.payouts), 7)
        first = result.orders[0]
        self.assertEqual(first.fees_cents, 1965)  # 15.15 referral + 4.50 FBA
        self.assertEqual(first.fba_cents, 450)
        unmatched = [p for p in result.payouts
                     if p.payout_id == "AM-SET-3999"][0]
        self.assertEqual(unmatched.amount_cents, 1825)
        self.assertEqual(unmatched.order_ids, [])

    def test_facebook_file(self):
        result = import_csv(EXAMPLES / "facebook-payouts.csv")
        self.assertEqual(result.marketplace, "facebook")
        self.assertEqual(len(result.orders), 4)
        self.assertEqual(len(result.payouts), 4)
        self.assertEqual(result.orders[0].fees_cents, 650)

    def test_total_demo_orders(self):
        total = 0
        for name in ("ebay-payouts.csv", "etsy-payments.csv",
                     "amazon-settlement.csv", "facebook-payouts.csv"):
            total += len(import_csv(EXAMPLES / name).orders)
        self.assertEqual(total, 30)


class TestDetection(unittest.TestCase):
    def test_detect_each_marketplace(self):
        self.assertEqual(
            detect_marketplace(["order-id", "settlement-id", "referral-fee"]),
            "amazon")
        self.assertEqual(
            detect_marketplace(["Order ID", "Listing Fee", "Transaction Fee"]),
            "etsy")
        self.assertEqual(
            detect_marketplace(["Order ID", "Final Value Fee"]), "ebay")
        self.assertEqual(
            detect_marketplace(["Order ID", "Selling Fee"]), "facebook")

    def test_detect_unknown_returns_none(self):
        self.assertIsNone(detect_marketplace(["Foo", "Bar"]))

    def test_forced_marketplace_wins(self):
        result = import_csv(EXAMPLES / "facebook-payouts.csv",
                            marketplace="ebay")
        self.assertEqual(result.marketplace, "ebay")


class TestHeaderAliases(unittest.TestCase):
    def test_alternative_header_spellings(self):
        with tempfile.NamedTemporaryFile(
                "w", suffix=".csv", delete=False, encoding="utf-8") as fh:
            fh.write("Order Number,Sale Date,Item,Sale Price,Selling Fee,"
                     "Shipping,Tax,Payout Reference,Payout Date,"
                     "Payout Amount\n")
            fh.write("FB-9,2026-11-05,Table,65.00,6.50,5.00,5.20,"
                     "PAY-9,2026-11-08,53.50\n")
            path = fh.name
        result = import_csv(path, marketplace="facebook")
        self.assertEqual(len(result.orders), 1)
        self.assertEqual(result.orders[0].order_id, "FB-9")
        self.assertEqual(result.orders[0].gross_cents, 6500)


class TestBadRowTolerance(unittest.TestCase):
    def test_bad_amount_row_skipped_not_fatal(self):
        with tempfile.NamedTemporaryFile(
                "w", suffix=".csv", delete=False, encoding="utf-8") as fh:
            fh.write("Order ID,Sale Date,Item Title,Gross Amount,"
                     "Final Value Fee,Shipping Cost,Tax Collected,"
                     "Payout ID,Payout Date,Payout Amount\n")
            fh.write("EB-1,2026-11-02,Good Item,100.00,13.55,5.00,8.00,"
                     "PAY-1,2026-11-05,81.45\n")
            fh.write("EB-2,2026-11-03,Bad Item,not-a-number,13.55,5.00,"
                     "8.00,PAY-2,2026-11-06,81.45\n")
            fh.write("EB-3,2026-11-04,Another Good Item,50.00,6.93,4.00,"
                     "4.00,PAY-3,2026-11-07,39.07\n")
            path = fh.name
        result = import_ebay(path)
        self.assertEqual(len(result.orders), 2)
        self.assertEqual(result.skipped_rows, 1)
        self.assertTrue(any("line 3" in e for e in result.errors))
        self.assertEqual([o.order_id for o in result.orders],
                         ["EB-1", "EB-3"])

    def test_row_without_any_id_skipped(self):
        with tempfile.NamedTemporaryFile(
                "w", suffix=".csv", delete=False, encoding="utf-8") as fh:
            fh.write("Order ID,Sale Date,Gross Amount,Payout ID,"
                     "Payout Date,Payout Amount\n")
            # A row with neither an order id nor a payout id: skipped.
            fh.write(",,,,,\n")
            # A row with a payout id but no order id is a valid
            # payout-only row: it imports as a payout, not an order.
            fh.write(",,,PAY-9,2026-11-08,10.00\n")
            fh.write("EB-1,2026-11-02,100.00,PAY-1,2026-11-05,81.45\n")
            path = fh.name
        result = import_csv(path, marketplace="ebay")
        self.assertEqual(len(result.orders), 1)
        self.assertEqual(len(result.payouts), 2)
        self.assertEqual(result.skipped_rows, 1)

    def test_missing_file(self):
        result = import_csv("/nonexistent/file.csv", marketplace="ebay")
        self.assertEqual(result.orders, [])
        self.assertTrue(result.errors)


class TestPayoutAggregation(unittest.TestCase):
    def test_two_orders_share_one_payout(self):
        with tempfile.NamedTemporaryFile(
                "w", suffix=".csv", delete=False, encoding="utf-8") as fh:
            fh.write("Order ID,Sale Date,Item Title,Gross Amount,"
                     "Final Value Fee,Shipping Cost,Tax Collected,"
                     "Payout ID,Payout Date,Payout Amount\n")
            fh.write("T-1,2026-11-02,Item A,100.00,13.55,5.00,8.00,"
                     "PAY-1,2026-11-05,81.45\n")
            fh.write("T-2,2026-11-03,Item B,50.00,6.93,4.00,4.00,"
                     "PAY-1,2026-11-05,39.07\n")
            path = fh.name
        result = import_ebay(path)
        self.assertEqual(len(result.payouts), 1)
        payout = result.payouts[0]
        self.assertEqual(payout.amount_cents, 12052)
        self.assertEqual(payout.order_ids, ["T-1", "T-2"])
        self.assertEqual(payout.period_start, "2026-11-02")
        self.assertEqual(payout.period_end, "2026-11-03")


class TestDedup(unittest.TestCase):
    def test_reimport_skips_existing_rows(self):
        store, _tmp = _temp_store(self)
        config = effective_config(store)
        result = import_csv(EXAMPLES / "ebay-payouts.csv",
                            fee_tables=config.get("fee_tables"))
        first = store.add_import(result.orders, result.payouts,
                                 "ebay-payouts.csv")
        store.save()
        second = store.add_import(result.orders, result.payouts,
                                  "ebay-payouts.csv")
        self.assertEqual(first["added_orders"], 12)
        self.assertEqual(second["added_orders"], 0)
        self.assertEqual(second["skipped_orders"], 12)
        self.assertEqual(second["added_payouts"], 0)
        self.assertEqual(len(store.orders), 12)


if __name__ == "__main__":
    unittest.main()
