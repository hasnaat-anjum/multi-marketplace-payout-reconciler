"""Tests for configuration: defaults, overrides, show/set."""

import tempfile
import unittest
from pathlib import Path

from payout_reconciler.config import (describe_config, effective_config,
                                      set_config_value)
from payout_reconciler.store import Store


class TestConfig(unittest.TestCase):
    def _store(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return Store(Path(tmp.name) / "store.json")

    def test_defaults(self):
        store = self._store()
        config = effective_config(store)
        self.assertEqual(config["late_payout_days"], 14)
        self.assertEqual(config["currency_symbol"], "$")
        self.assertEqual(config["fee_mismatch_threshold_cents"], 100)
        self.assertEqual(config["match_window_days"], 30)
        self.assertEqual(config["fee_tables"]["ebay"]["pct"], "13.25")

    def test_set_plain_value_persists(self):
        store = self._store()
        key, old, new = set_config_value(store, "late_payout_days", "21")
        self.assertEqual((key, old, new), ("late_payout_days", 14, 21))
        reloaded = Store(store.path)
        self.assertEqual(effective_config(reloaded)["late_payout_days"], 21)

    def test_set_fee_rate(self):
        store = self._store()
        set_config_value(store, "fees.mercari.pct", "8.5")
        config = effective_config(Store(store.path))
        self.assertEqual(config["fee_tables"]["mercari"]["pct"], "8.5")

    def test_set_fee_fixed(self):
        store = self._store()
        set_config_value(store, "fees.ebay.fixed_cents", "25")
        config = effective_config(Store(store.path))
        self.assertEqual(config["fee_tables"]["ebay"]["fixed_cents"], 25)

    def test_unknown_key_rejected(self):
        store = self._store()
        with self.assertRaises(ValueError):
            set_config_value(store, "not_a_setting", "1")
        with self.assertRaises(ValueError):
            set_config_value(store, "fees.ebay.bogus", "1")

    def test_describe_config(self):
        store = self._store()
        text = describe_config(effective_config(store))
        self.assertIn("late_payout_days: 14", text)
        self.assertIn("ebay", text)
        self.assertIn("13.25%", text)


if __name__ == "__main__":
    unittest.main()
