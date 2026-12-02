"""Tests for the Order and Payout data models."""

import unittest

from payout_reconciler.models import (ORDER_AWAITING, ORDER_PAID,
                                      PAYOUT_UNMATCHED, Order, Payout)


class TestOrder(unittest.TestCase):
    def test_defaults(self):
        order = Order(order_id="EB-1", marketplace="ebay")
        self.assertEqual(order.status, ORDER_AWAITING)
        self.assertEqual(order.gross_cents, 0)
        self.assertEqual(order.paid_cents, 0)

    def test_dict_round_trip(self):
        order = Order(order_id="EB-1", marketplace="ebay",
                      order_date="2026-11-02", gross_cents=12000,
                      fees_cents=1620, shipping_cents=800, tax_cents=960,
                      payout_id="EB-PAY-1", paid_cents=9580,
                      expected_net_cents=9580, status=ORDER_PAID)
        restored = Order.from_dict(order.to_dict())
        self.assertEqual(restored, order)

    def test_key_is_case_insensitive(self):
        a = Order(order_id="EB-1", marketplace="eBay")
        b = Order(order_id="EB-1", marketplace="ebay")
        self.assertEqual(a.key(), b.key())

    def test_from_dict_ignores_unknown_fields(self):
        order = Order.from_dict({"order_id": "X", "marketplace": "ebay",
                                 "surprise_field": 123})
        self.assertEqual(order.order_id, "X")


class TestPayout(unittest.TestCase):
    def test_defaults(self):
        payout = Payout(payout_id="P-1", marketplace="etsy")
        self.assertEqual(payout.status, PAYOUT_UNMATCHED)
        self.assertEqual(payout.order_ids, [])

    def test_dict_round_trip(self):
        payout = Payout(payout_id="P-1", marketplace="etsy",
                        payout_date="2026-11-06", amount_cents=3527,
                        period_start="2026-11-03", period_end="2026-11-03",
                        order_ids=["ET-2001"])
        self.assertEqual(Payout.from_dict(payout.to_dict()), payout)

    def test_key_includes_amount_and_date(self):
        a = Payout(payout_id="P-1", marketplace="ebay",
                   payout_date="2026-11-05", amount_cents=1000)
        b = Payout(payout_id="P-1", marketplace="ebay",
                   payout_date="2026-11-05", amount_cents=2000)
        self.assertNotEqual(a.key(), b.key())


if __name__ == "__main__":
    unittest.main()
