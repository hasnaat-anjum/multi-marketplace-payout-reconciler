"""Tests for P&L, tax summaries, timeliness and report renderers."""

import json
import unittest

from payout_reconciler.config import effective_config
from payout_reconciler.reconcile import reconcile
from payout_reconciler.reports import (monthly_pnl, payout_timeliness,
                                       render_csv, render_html, render_json,
                                       render_markdown, render_terminal,
                                       tax_summary)
try:  # package-style discovery (tests.test_reports)
    from .test_reconcile import load_demo_store
except ImportError:  # top-level discovery (python -m unittest discover -s tests)
    from test_reconcile import load_demo_store


class TestMonthlyPnl(unittest.TestCase):
    def setUp(self):
        self.store, self.config = load_demo_store(self)
        self.pnl = monthly_pnl(self.store.orders, self.store.payouts)

    def test_blended_totals(self):
        blended = self.pnl["blended"]
        self.assertEqual(blended["gross_cents"], 311649)
        self.assertEqual(blended["fees_cents"], 41169)
        self.assertEqual(blended["shipping_cents"], 16240)
        self.assertEqual(blended["net_cents"], 254240)
        self.assertEqual(blended["payouts_cents"], 228285)
        self.assertEqual(blended["orders"], 30)
        # 228285 / 254620 = 89.66% -> 89.7%.
        self.assertEqual(blended["coverage_pct"], 89.7)

    def test_channel_rows(self):
        november = self.pnl["months"]["2026-11"]["channels"]
        self.assertEqual(november["ebay"]["gross_cents"], 155500)
        self.assertEqual(november["ebay"]["fees_cents"], 20965)
        self.assertEqual(november["etsy"]["gross_cents"], 63000)
        self.assertEqual(november["amazon"]["gross_cents"], 63149)
        self.assertEqual(november["facebook"]["gross_cents"], 30000)
        self.assertEqual(november["amazon"]["net_cents"], 50821)

    def test_month_filter(self):
        empty = monthly_pnl(self.store.orders, self.store.payouts,
                            month="2026-10")
        self.assertEqual(empty["months"], {})
        self.assertEqual(empty["blended"]["gross_cents"], 0)


class TestTaxSummary(unittest.TestCase):
    def setUp(self):
        self.store, self.config = load_demo_store(self)

    def test_annual_totals(self):
        summary = tax_summary(self.store.orders, "2026")
        self.assertEqual(summary["total_gross_cents"], 311649)
        self.assertEqual(summary["total_fees_cents"], 41169)
        self.assertEqual(summary["total_net_cents"], 254240)
        self.assertEqual(summary["channels"]["ebay"]["gross_cents"], 155500)
        self.assertEqual(summary["channels"]["ebay"]["orders"], 12)
        self.assertIn("1099-K", summary["note_1099k"])
        self.assertIn("$600", summary["note_1099k"])

    def test_empty_year(self):
        summary = tax_summary(self.store.orders, "2020")
        self.assertEqual(summary["total_gross_cents"], 0)
        self.assertEqual(summary["channels"], {})


class TestTimeliness(unittest.TestCase):
    def setUp(self):
        self.store, self.config = load_demo_store(self)

    def test_ebay_average(self):
        stats = payout_timeliness(self.store.orders)
        # eBay gaps: 3,3,3,3,3,4,3,3,2,3,18 = 48 days over 11 orders.
        self.assertEqual(stats["ebay"]["orders"], 11)
        self.assertEqual(stats["ebay"]["avg_days"], 4.4)
        self.assertEqual(stats["ebay"]["max_days"], 18)
        self.assertEqual(stats["_overall"]["orders"], 28)


class TestRenderers(unittest.TestCase):
    def setUp(self):
        self.store, self.config = load_demo_store(self)
        self.rec = reconcile(self.store, self.config)
        self.pnl = monthly_pnl(self.store.orders, self.store.payouts)

    def test_terminal(self):
        text = render_terminal(self.pnl, self.rec)
        self.assertIn("$3,116.49", text)
        self.assertIn("$2,542.40", text)
        self.assertIn("89.7%", text)

    def test_markdown(self):
        text = render_markdown(self.pnl, self.rec)
        self.assertIn("# Multi-Marketplace Payout Report", text)
        self.assertIn("$3,116.49", text)
        self.assertIn("EB-1012", text)
        self.assertIn("| ebay |", text)

    def test_json(self):
        data = json.loads(render_json(self.pnl, self.rec))
        self.assertEqual(data["blended"]["gross_cents"], 311649)
        self.assertEqual(len(data["discrepancies"]), 7)
        self.assertEqual(data["reconciliation_summary"]["total_orders"], 30)

    def test_csv(self):
        rows = render_csv(self.pnl).strip().splitlines()
        self.assertEqual(rows[0].split(",")[0], "month")
        # One row per channel in November 2026.
        self.assertEqual(len(rows), 5)
        ebay_row = [r for r in rows if ",ebay," in r][0]
        self.assertIn("1555.00", ebay_row)

    def test_html_is_self_contained(self):
        page = render_html(self.pnl, self.rec)
        self.assertIn("<svg", page)
        self.assertIn("$3,116.49", page)
        self.assertNotIn("<script", page.lower())
        self.assertNotIn("http://", page)
        self.assertNotIn("https://", page)


if __name__ == "__main__":
    unittest.main()
