"""Tests for the alerts list: severity ranking and amounts."""

import unittest

from payout_reconciler.alerts import build_alerts, format_alerts
from payout_reconciler.reconcile import reconcile
try:  # package-style discovery (tests.test_alerts)
    from .test_reconcile import load_demo_store
except ImportError:  # top-level discovery (python -m unittest discover -s tests)
    from test_reconcile import load_demo_store


class TestAlerts(unittest.TestCase):
    def setUp(self):
        self.store, self.config = load_demo_store(self)
        self.rec = reconcile(self.store, self.config)
        self.alerts = build_alerts(self.rec)

    def test_count_and_severities(self):
        self.assertEqual(len(self.alerts), 7)
        severities = [a.severity for a in self.alerts]
        self.assertEqual(severities.count("critical"), 4)
        self.assertEqual(severities.count("warning"), 3)
        self.assertEqual(severities.count("info"), 0)

    def test_critical_first_then_largest_amount(self):
        self.assertEqual(self.alerts[0].severity, "critical")
        critical = [a for a in self.alerts if a.severity == "critical"]
        amounts = [a.amount_cents for a in critical]
        self.assertEqual(amounts, sorted(amounts, reverse=True))
        # Largest critical problem: the $144.85 unpaid eBay order.
        self.assertEqual(self.alerts[0].ref, "EB-1012")
        self.assertEqual(self.alerts[0].amount_cents, 14485)

    def test_alert_fields(self):
        short = [a for a in self.alerts if a.kind == "short_payment"][0]
        self.assertEqual(short.title, "Short payment")
        self.assertEqual(short.amount_cents, 500)
        self.assertEqual(short.marketplace, "etsy")
        data = short.to_dict()
        self.assertEqual(data["amount"], "$5.00")

    def test_format_empty(self):
        self.assertIn("No alerts", format_alerts([]))

    def test_format_lists_amounts(self):
        text = format_alerts(self.alerts)
        self.assertIn("$144.85", text)
        self.assertIn("CRITICAL", text)
        self.assertIn("WARNING", text)


if __name__ == "__main__":
    unittest.main()
