"""End-to-end CLI tests: run the real commands as a subprocess."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def run_cli(*args, store_path):
    cmd = [sys.executable, "-m", "payout_reconciler",
           "--store", str(store_path)] + list(args)
    return subprocess.run(cmd, cwd=PROJECT_ROOT, capture_output=True,
                          text=True, timeout=60)


class TestCliEndToEnd(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = Path(self.tmp.name) / "store.json"

    def _load_demo(self):
        result = run_cli("demo", store_path=self.store)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("30 orders", result.stdout)

    def test_demo_then_dashboard(self):
        self._load_demo()
        result = run_cli("dashboard", store_path=self.store)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("$3,116.49", result.stdout)
        self.assertIn("$2,542.40", result.stdout)
        self.assertIn("ebay", result.stdout)

    def test_reconcile_reports_discrepancies(self):
        self._load_demo()
        result = run_cli("reconcile", "--verbose", store_path=self.store)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Discrepancies: 7", result.stdout)
        self.assertIn("2 unpaid orders", result.stdout)
        self.assertIn("1 short payments", result.stdout)

    def test_alerts(self):
        self._load_demo()
        result = run_cli("alerts", store_path=self.store)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Short payment", result.stdout)
        self.assertIn("$5.00", result.stdout)
        critical = run_cli("alerts", "--severity", "critical",
                           store_path=self.store)
        self.assertIn("CRITICAL", critical.stdout)
        self.assertNotIn("WARNING", critical.stdout)

    def test_report_json(self):
        self._load_demo()
        result = run_cli("report", "--format", "json", store_path=self.store)
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual(data["blended"]["gross_cents"], 311649)
        self.assertEqual(len(data["discrepancies"]), 7)

    def test_report_markdown_to_file(self):
        self._load_demo()
        out = Path(self.tmp.name) / "report.md"
        result = run_cli("report", "--format", "markdown", "--output",
                         str(out), store_path=self.store)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(out.exists())
        self.assertIn("$3,116.49", out.read_text())

    def test_tax(self):
        self._load_demo()
        result = run_cli("tax", "--year", "2026", store_path=self.store)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("$3,116.49", result.stdout)
        self.assertIn("1099-K", result.stdout)

    def test_config_show_and_set(self):
        show = run_cli("config", "show", store_path=self.store)
        self.assertEqual(show.returncode, 0, show.stderr)
        self.assertIn("late_payout_days: 14", show.stdout)
        set_result = run_cli("config", "set", "late_payout_days", "21",
                             store_path=self.store)
        self.assertEqual(set_result.returncode, 0, set_result.stderr)
        self.assertIn("14 -> 21", set_result.stdout)
        show2 = run_cli("config", "show", store_path=self.store)
        self.assertIn("late_payout_days: 21", show2.stdout)

    def test_import_twice_does_not_double_count(self):
        ebay = PROJECT_ROOT / "examples" / "ebay-payouts.csv"
        first = run_cli("import", str(ebay), store_path=self.store)
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertIn("12 added", first.stdout)
        second = run_cli("import", str(ebay), store_path=self.store)
        self.assertIn("0 added, 12 skipped", second.stdout)

    def test_help(self):
        result = subprocess.run(
            [sys.executable, "-m", "payout_reconciler", "--help"],
            cwd=PROJECT_ROOT, capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0)
        self.assertIn("reconcile", result.stdout)


if __name__ == "__main__":
    unittest.main()
