"""Tests for the fee tables and fee engine."""

import unittest

from payout_reconciler.fees import (DEFAULT_FEE_TABLES, expected_fee_cents,
                                    expected_net_cents, get_fee_table,
                                    list_marketplaces, normalise_marketplace)


class TestFeeEngine(unittest.TestCase):
    def test_ebay_13_25_plus_30c(self):
        # $100.00 sale -> 13.25% ($13.25) + $0.30 = $13.55.
        self.assertEqual(expected_fee_cents("ebay", 10000), 1355)

    def test_ebay_rounding(self):
        # $85.00 -> 13.25% = $11.2625 -> $11.26, + $0.30 = $11.56.
        self.assertEqual(expected_fee_cents("ebay", 8500), 1156)

    def test_etsy_6_5_plus_50c(self):
        # $80.00 -> 6.5% ($5.20) + $0.50 = $5.70.
        self.assertEqual(expected_fee_cents("etsy", 8000), 570)

    def test_amazon_referral_plus_fba(self):
        # $99.00 -> 15% ($14.85) + $0.30 = $15.15; + $4.50 FBA = $19.65.
        self.assertEqual(expected_fee_cents("amazon", 9900, fba_cents=450),
                         1965)

    def test_amazon_without_fba(self):
        self.assertEqual(expected_fee_cents("amazon", 9900), 1515)

    def test_facebook_10_percent(self):
        self.assertEqual(expected_fee_cents("facebook", 6500), 650)

    def test_poshmark_20_percent(self):
        self.assertEqual(expected_fee_cents("poshmark", 10000), 2000)

    def test_depop_10_percent(self):
        self.assertEqual(expected_fee_cents("depop", 10000), 1000)

    def test_mercari_variable_defaults_to_zero(self):
        self.assertEqual(expected_fee_cents("mercari", 10000), 0)

    def test_unknown_marketplace_returns_none(self):
        self.assertIsNone(expected_fee_cents("not-a-marketplace", 10000))
        self.assertIsNone(expected_net_cents("not-a-marketplace", 10000))

    def test_custom_tables_override(self):
        tables = {"ebay": {"pct": "10", "fixed_cents": 0,
                           "description": "test"}}
        self.assertEqual(expected_fee_cents("ebay", 10000, tables=tables),
                         1000)


class TestExpectedNet(unittest.TestCase):
    def test_ebay_net(self):
        # $120.00 - $16.20 fees - $8.00 shipping = $95.80.
        self.assertEqual(
            expected_net_cents("ebay", 12000, shipping_cents=800), 9580)

    def test_tax_is_excluded(self):
        # Tax collected is passed through, not part of the seller's net,
        # so it never appears in the expected-net calculation.
        self.assertEqual(
            expected_net_cents("etsy", 4200, shipping_cents=350), 3527)


class TestMarketplaceNames(unittest.TestCase):
    def test_normalise(self):
        self.assertEqual(normalise_marketplace("eBay"), "ebay")
        self.assertEqual(normalise_marketplace("Facebook Marketplace"),
                         "facebook")
        self.assertEqual(normalise_marketplace("FB"), "facebook")

    def test_list_marketplaces(self):
        names = list_marketplaces()
        for expected in ("ebay", "etsy", "amazon", "facebook", "depop",
                         "mercari", "poshmark"):
            self.assertIn(expected, names)

    def test_get_fee_table(self):
        table = get_fee_table("ebay")
        self.assertEqual(table["pct"], "13.25")
        self.assertIsNone(get_fee_table("unknown"))
        self.assertEqual(DEFAULT_FEE_TABLES["etsy"]["fixed_cents"], 50)


if __name__ == "__main__":
    unittest.main()
