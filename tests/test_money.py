"""Tests for money helpers: integer cents, no float money math."""

import unittest
from datetime import date

from payout_reconciler.money import (cents_to_dollars, days_between,
                                     format_money, parse_date, percentage_of,
                                     to_cents)


class TestToCents(unittest.TestCase):
    def test_plain_string(self):
        self.assertEqual(to_cents("12.34"), 1234)

    def test_dollar_sign_and_commas(self):
        self.assertEqual(to_cents("$1,234.56"), 123456)

    def test_accounting_negative(self):
        self.assertEqual(to_cents("(12.34)"), -1234)

    def test_minus_sign(self):
        self.assertEqual(to_cents("-5.00"), -500)

    def test_plus_sign(self):
        self.assertEqual(to_cents("+7.50"), 750)

    def test_empty_and_none_are_zero(self):
        self.assertEqual(to_cents(""), 0)
        self.assertEqual(to_cents(None), 0)

    def test_int_is_dollars(self):
        self.assertEqual(to_cents(10), 1000)

    def test_float_uses_decimal_string(self):
        self.assertEqual(to_cents(12.34), 1234)

    def test_half_up_rounding(self):
        # $10.005 rounds half-up to 1001 cents, not banker's 1000.
        self.assertEqual(to_cents("10.005"), 1001)
        self.assertEqual(to_cents("2.675"), 268)

    def test_no_cents(self):
        self.assertEqual(to_cents("42"), 4200)

    def test_invalid_raises(self):
        with self.assertRaises(ValueError):
            to_cents("abc")
        with self.assertRaises(ValueError):
            to_cents("12.34.56")

    def test_no_float_drift(self):
        # The classic float trap: 0.1 + 0.2 must not leak into money.
        self.assertEqual(to_cents("0.10") + to_cents("0.20"), 30)


class TestFormatMoney(unittest.TestCase):
    def test_basic(self):
        self.assertEqual(format_money(123456), "$1,234.56")

    def test_negative(self):
        self.assertEqual(format_money(-500), "-$5.00")

    def test_zero(self):
        self.assertEqual(format_money(0), "$0.00")

    def test_custom_symbol(self):
        self.assertEqual(format_money(1000, symbol="£"), "£10.00")


class TestCentsToDollars(unittest.TestCase):
    def test_basic(self):
        self.assertEqual(cents_to_dollars(123456), "1234.56")

    def test_negative(self):
        self.assertEqual(cents_to_dollars(-500), "-5.00")

    def test_zero(self):
        self.assertEqual(cents_to_dollars(0), "0.00")

    def test_no_float_drift(self):
        # Values that float division would render imprecisely stay exact.
        self.assertEqual(cents_to_dollars(311649), "3116.49")


class TestPercentageOf(unittest.TestCase):
    def test_ebay_rate(self):
        # 13.25% of $85.00 is $11.2625 -> 1126 cents (half-up).
        self.assertEqual(percentage_of(8500, 13.25), 1126)

    def test_exact(self):
        self.assertEqual(percentage_of(10000, 13.25), 1325)

    def test_zero(self):
        self.assertEqual(percentage_of(0, 15), 0)


class TestParseDate(unittest.TestCase):
    def test_iso(self):
        self.assertEqual(parse_date("2026-11-02"), date(2026, 11, 2))

    def test_us_format(self):
        self.assertEqual(parse_date("11/05/2026"), date(2026, 11, 5))

    def test_empty_and_garbage(self):
        self.assertIsNone(parse_date(""))
        self.assertIsNone(parse_date(None))
        self.assertIsNone(parse_date("not a date"))

    def test_date_passthrough(self):
        self.assertEqual(parse_date(date(2026, 1, 1)), date(2026, 1, 1))


class TestDaysBetween(unittest.TestCase):
    def test_gap(self):
        self.assertEqual(days_between("2026-11-02", "2026-11-20"), 18)

    def test_same_day(self):
        self.assertEqual(days_between("2026-11-02", "2026-11-02"), 0)

    def test_missing_date(self):
        self.assertIsNone(days_between("", "2026-11-02"))


if __name__ == "__main__":
    unittest.main()
