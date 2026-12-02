"""Command-line interface.

Subcommands (run ``payout-reconciler <command> --help`` for details):

    import      import a marketplace payout CSV into the store
    reconcile   match payouts to orders and flag discrepancies
    dashboard   totals, per-channel table, discrepancies, timeliness
    report      P&L report in terminal, markdown, JSON, CSV or HTML
    alerts      severity-ranked alerts with exact dollar amounts
    tax         annual tax-ready summary per marketplace
    config      show or change settings (fees, thresholds, currency)
    demo        load the built-in demo dataset (30 orders, Nov 2026)

All money is integer cents internally; amounts print as dollars.
"""

from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

from .alerts import build_alerts, format_alerts
from .config import (describe_config, effective_config, set_config_value)
from .fees import list_marketplaces
from .importers import import_csv
from .money import cents_to_dollars, format_money
from .reconcile import reconcile
from .reports import (monthly_pnl, payout_timeliness, render_csv,
                      render_html, render_json, render_markdown,
                      render_terminal, tax_summary)
from .store import Store

VERSION = "1.0.0"

EXAMPLES_DIR = Path(__file__).resolve().parent.parent / "examples"
DEMO_FILES = [
    ("ebay-payouts.csv", "ebay"),
    ("etsy-payments.csv", "etsy"),
    ("amazon-settlement.csv", "amazon"),
    ("facebook-payouts.csv", "facebook"),
]


def _store(args) -> Store:
    return Store(args.store)


def _config(store: Store) -> dict:
    return effective_config(store)


def _symbol(config: dict) -> str:
    return config.get("currency_symbol", "$")


def cmd_import(args) -> int:
    store = _store(args)
    config = _config(store)
    result = import_csv(args.file, marketplace=args.marketplace,
                        fee_tables=config.get("fee_tables"))
    if result.errors and not result.orders and not result.payouts:
        print(f"Import failed for {args.file}:")
        for error in result.errors:
            print(f"  - {error}")
        return 1
    summary = store.add_import(result.orders, result.payouts, args.file,
                               result.errors)
    store.save()
    print(f"Imported {args.file} ({result.marketplace or 'unknown marketplace'})")
    print(f"  Orders:  {summary['added_orders']} added, "
          f"{summary['skipped_orders']} skipped (already in store)")
    print(f"  Payouts: {summary['added_payouts']} added, "
          f"{summary['skipped_payouts']} skipped (already in store)")
    print(f"  Rows:    {result.imported_rows} imported, "
          f"{result.skipped_rows} skipped")
    if result.errors:
        print("  Row errors (skipped, import continued):")
        for error in result.errors[:10]:
            print(f"    - {error}")
        if len(result.errors) > 10:
            print(f"    ... and {len(result.errors) - 10} more")
    return 0


def cmd_reconcile(args) -> int:
    store = _store(args)
    config = _config(store)
    rec = reconcile(store, config)
    store.update_statuses(
        [r.order for r in rec.order_results],
        [r.payout for r in rec.payout_results])
    store.save()
    symbol = _symbol(config)
    summary = rec.summary
    print("Reconciliation complete")
    print(f"  Orders: {summary['total_orders']} -- "
          f"{summary['matched_orders']} paid, "
          f"{summary['partially_paid_orders']} partially paid, "
          f"{summary['awaiting_payout_orders']} awaiting payout, "
          f"{summary['refunded_orders']} refunded")
    print(f"  Payouts: {summary['total_payouts']} totalling "
          f"{format_money(summary['total_payouts_cents'], symbol)}")
    print(f"  Expected net: "
          f"{format_money(summary['total_expected_net_cents'], symbol)}")
    print(f"  Discrepancies: {summary['total_discrepancies']}")
    for kind, label in (
            ("unmatched_order", "unpaid orders"),
            ("short_payment", "short payments"),
            ("fee_mismatch", "fee mismatches"),
            ("duplicate_payout", "duplicate payouts"),
            ("late_payout", "late payouts"),
            ("unmatched_payout", "unmatched payouts"),
            ("overpayment", "overpayments")):
        count = summary.get({
            "unmatched_order": "unmatched_orders",
            "short_payment": "short_payments",
            "fee_mismatch": "fee_mismatches",
            "duplicate_payout": "duplicate_payouts",
            "late_payout": "late_payouts",
            "unmatched_payout": "unmatched_payouts",
            "overpayment": "overpayments",
        }[kind], 0)
        if count:
            print(f"    {count} {label}")
    if args.verbose:
        for disc in rec.discrepancies:
            print(f"  [{disc.severity}] {disc.kind} {disc.marketplace} "
                  f"{disc.ref}: {disc.message}")
    return 0


def cmd_dashboard(args) -> int:
    store = _store(args)
    config = _config(store)
    symbol = _symbol(config)
    rec = reconcile(store, config)
    pnl = monthly_pnl(store.orders, store.payouts)
    blended = pnl["blended"]
    print("PAYOUT DASHBOARD")
    print("=" * 16)
    print(f"Orders:          {blended['orders']}")
    print(f"Gross sales:     {format_money(blended['gross_cents'], symbol)}")
    print(f"Marketplace fees: {format_money(blended['fees_cents'], symbol)}")
    print(f"Shipping:        {format_money(blended['shipping_cents'], symbol)}")
    print(f"Net profit:      {format_money(blended['net_cents'], symbol)}")
    print(f"Payouts received:{format_money(blended['payouts_cents'], symbol)} "
          f"({blended['coverage_pct']:.1f}% of expected net)")
    print(f"Discrepancies:   {rec.summary['total_discrepancies']}")
    print()
    print("PER-CHANNEL (all months)")
    print(f"  {'Channel':<10} {'Orders':>6} {'Gross':>11} {'Fees':>11} "
          f"{'Net':>11} {'Payouts':>11} {'Cover':>7}")
    per_channel = {}
    for month_data in pnl["months"].values():
        for channel, row in month_data["channels"].items():
            agg = per_channel.setdefault(channel, {
                "orders": 0, "gross_cents": 0, "fees_cents": 0,
                "net_cents": 0, "payouts_cents": 0,
                "expected_net_cents": 0})
            for key in agg:
                agg[key] += row[key]
    for channel in sorted(per_channel):
        row = per_channel[channel]
        coverage = (round(row["payouts_cents"] / row["expected_net_cents"] * 100, 1)
                    if row["expected_net_cents"] else 0.0)
        print(f"  {channel:<10} {row['orders']:>6} "
              f"{format_money(row['gross_cents'], symbol):>11} "
              f"{format_money(row['fees_cents'], symbol):>11} "
              f"{format_money(row['net_cents'], symbol):>11} "
              f"{format_money(row['payouts_cents'], symbol):>11} "
              f"{coverage:>6.1f}%")
    print()
    print("PAYOUT TIMELINESS (avg days sale -> payout)")
    for channel, stats in payout_timeliness(store.orders).items():
        if channel == "_overall":
            continue
        print(f"  {channel:<10} {stats['avg_days']:.1f} days avg "
              f"(max {stats['max_days']}, {stats['orders']} orders)")
    print()
    print("RECENT DISCREPANCIES (worst first)")
    for disc in rec.discrepancies[:8]:
        print(f"  [{disc.severity}] {disc.kind} {disc.marketplace} "
              f"{disc.ref} -- {format_money(disc.amount_cents, symbol)}: "
              f"{disc.message}")
    if not rec.discrepancies:
        print("  None -- everything reconciles cleanly.")
    return 0


def cmd_report(args) -> int:
    store = _store(args)
    config = _config(store)
    symbol = _symbol(config)
    rec = reconcile(store, config)
    pnl = monthly_pnl(store.orders, store.payouts, month=args.month)
    if args.format == "terminal":
        output = render_terminal(pnl, rec, symbol)
    elif args.format == "markdown":
        output = render_markdown(pnl, rec, symbol)
    elif args.format == "json":
        output = render_json(pnl, rec, symbol)
    elif args.format == "csv":
        output = render_csv(pnl)
    elif args.format == "html":
        output = render_html(pnl, rec, symbol)
    else:  # pragma: no cover - argparse restricts choices
        output = ""
    if args.output:
        Path(args.output).write_text(output, encoding="utf-8")
        print(f"Report written to {args.output}")
    else:
        print(output)
    return 0


def cmd_alerts(args) -> int:
    store = _store(args)
    config = _config(store)
    rec = reconcile(store, config)
    alerts = build_alerts(rec, _symbol(config))
    if args.severity != "all":
        alerts = [a for a in alerts if a.severity == args.severity]
    print(format_alerts(alerts, _symbol(config)))
    return 0


def cmd_tax(args) -> int:
    store = _store(args)
    config = _config(store)
    symbol = _symbol(config)
    year = args.year
    if not year:
        years = sorted({(o.order_date or "")[:4] for o in store.orders
                        if o.order_date})
        year = years[-1] if years else str(date.today().year)
    summary = tax_summary(store.orders, year)
    print(f"TAX SUMMARY -- {summary['year']}")
    print(f"  {'Marketplace':<12} {'Orders':>6} {'Gross':>11} {'Fees':>11} "
          f"{'Net':>11}")
    for channel, row in summary["channels"].items():
        print(f"  {channel:<12} {row['orders']:>6} "
              f"{format_money(row['gross_cents'], symbol):>11} "
              f"{format_money(row['fees_cents'], symbol):>11} "
              f"{format_money(row['net_cents'], symbol):>11}")
    print(f"  {'TOTAL':<12} {sum(r['orders'] for r in summary['channels'].values()):>6} "
          f"{format_money(summary['total_gross_cents'], symbol):>11} "
          f"{format_money(summary['total_fees_cents'], symbol):>11} "
          f"{format_money(summary['total_net_cents'], symbol):>11}")
    print()
    print(summary["note_1099k"])
    if args.export:
        path = Path(args.export)
        rows = [["marketplace", "orders", "gross", "fees", "net"]]
        for channel, row in summary["channels"].items():
            rows.append([channel, row["orders"],
                         cents_to_dollars(row["gross_cents"]),
                         cents_to_dollars(row["fees_cents"]),
                         cents_to_dollars(row["net_cents"])])
        import csv as csv_module
        with open(path, "w", encoding="utf-8", newline="") as fh:
            csv_module.writer(fh).writerows(rows)
        print(f"\nTax summary exported to {path}")
    return 0


def cmd_config(args) -> int:
    store = _store(args)
    if args.action == "show":
        print(describe_config(_config(store)))
        print()
        print(f"Fee tables known: {', '.join(list_marketplaces())}")
        return 0
    if args.action == "set":
        try:
            key, old, new = set_config_value(store, args.key, args.value)
        except (ValueError, KeyError) as exc:
            print(f"Error: {exc}")
            return 1
        print(f"{key}: {old} -> {new}")
        return 0
    return 1


def cmd_demo(args) -> int:
    store = _store(args)
    config = _config(store)
    all_orders, all_payouts = [], []
    total_errors = []
    for filename, marketplace in DEMO_FILES:
        path = EXAMPLES_DIR / filename
        result = import_csv(path, marketplace=marketplace,
                            fee_tables=config.get("fee_tables"))
        if not result.orders and not result.payouts:
            print(f"Demo file failed: {path}")
            for error in result.errors:
                print(f"  - {error}")
            return 1
        total_errors.extend(result.errors)
        all_orders.extend(result.orders)
        all_payouts.extend(result.payouts)
    store.replace_all(all_orders, all_payouts)
    store.record_import("demo dataset (examples/*.csv)", len(all_orders), 0,
                        len(all_payouts), 0, total_errors)
    store.save()
    print(f"Demo dataset loaded: {len(all_orders)} orders, "
          f"{len(all_payouts)} payouts across Nov 2026")
    print("Run `payout-reconciler reconcile`, `dashboard`, `alerts` or "
          "`report` to explore it.")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="payout-reconciler",
        description="Reconcile multi-marketplace payouts against orders "
                    "and fees -- free, local, and open source. All money "
                    "is tracked in integer cents; no floats, ever.")
    parser.add_argument("--version", action="version",
                        version=f"%(prog)s {VERSION}")
    parser.add_argument(
        "--store",
        default=None,
        help="path to the JSON store file "
             "(default: ~/.payout_reconciler/store.json)")
    sub = parser.add_subparsers(dest="command", required=True)

    p_import = sub.add_parser(
        "import",
        help="Import a marketplace payout CSV into the store",
        description="Import a marketplace payout CSV. The marketplace is "
                    "auto-detected from the headers unless --marketplace "
                    "is given. Bad rows are skipped and reported, never "
                    "fatal. Re-importing the same file is safe: rows "
                    "already in the store are skipped.")
    p_import.add_argument("file", help="CSV file to import")
    p_import.add_argument("--marketplace",
                          choices=["ebay", "etsy", "amazon", "facebook",
                                   "depop", "mercari", "poshmark"],
                          help="force the marketplace instead of "
                               "auto-detecting it from headers")
    p_import.set_defaults(func=cmd_import)

    p_rec = sub.add_parser(
        "reconcile",
        help="Match payouts to orders and flag discrepancies",
        description="Match every payout to its orders (by payout reference, "
                    "falling back to amount + date-window matching) and "
                    "flag unmatched orders, short payments, fee mismatches, "
                    "duplicate payouts, late payouts and unmatched payouts. "
                    "Statuses are saved back to the store.")
    p_rec.add_argument("--verbose", "-v", action="store_true",
                       help="list every discrepancy, not just the counts")
    p_rec.set_defaults(func=cmd_reconcile)

    p_dash = sub.add_parser(
        "dashboard",
        help="Totals, per-channel table, discrepancies, timeliness",
        description="One-screen overview: blended totals, a per-channel "
                    "table, average payout delay per channel, and the "
                    "worst discrepancies first.")
    p_dash.set_defaults(func=cmd_dashboard)

    p_report = sub.add_parser(
        "report",
        help="Monthly P&L report in terminal, markdown, JSON, CSV or HTML",
        description="Monthly profit & loss per channel and blended, with "
                    "the reconciliation summary. HTML output is a "
                    "self-contained page with inline SVG charts (no JS).")
    p_report.add_argument("--format", choices=["terminal", "markdown",
                                               "json", "csv", "html"],
                          default="terminal",
                          help="output format (default: terminal)")
    p_report.add_argument("--month", default=None,
                          help="limit to one month, e.g. 2026-11")
    p_report.add_argument("--output", "-o", default=None,
                          help="write the report to a file instead of stdout")
    p_report.set_defaults(func=cmd_report)

    p_alerts = sub.add_parser(
        "alerts",
        help="Severity-ranked alerts with exact dollar amounts",
        description="Every discrepancy as an alert, critical first, "
                    "largest amounts first within each severity.")
    p_alerts.add_argument("--severity",
                          choices=["all", "critical", "warning", "info"],
                          default="all", help="filter by severity")
    p_alerts.set_defaults(func=cmd_alerts)

    p_tax = sub.add_parser(
        "tax",
        help="Annual tax-ready summary per marketplace",
        description="Annual gross, fees and net per marketplace, with a "
                    "1099-K informational note (US $600 threshold). "
                    "Informational only -- not tax advice.")
    p_tax.add_argument("--year", default=None,
                       help="tax year, e.g. 2026 (default: latest year "
                            "in the data)")
    p_tax.add_argument("--export", default=None,
                       help="also write the summary to a CSV file")
    p_tax.set_defaults(func=cmd_tax)

    p_config = sub.add_parser(
        "config",
        help="Show or change settings (fees, thresholds, currency)",
        description="View the effective configuration or change one value. "
                    "Examples: `config set late_payout_days 21`, "
                    "`config set fees.ebay.pct 13.0`, "
                    "`config set fees.mercari.pct 8.5`.")
    p_config.add_argument("action", choices=["show", "set"])
    p_config.add_argument("key", nargs="?", help="setting to change")
    p_config.add_argument("value", nargs="?", help="new value")
    p_config.set_defaults(func=cmd_config)

    p_demo = sub.add_parser(
        "demo",
        help="Load the built-in demo dataset (30 orders, Nov 2026)",
        description="Load the example CSVs from examples/ into the store "
                    "so every command can be tried immediately. This "
                    "replaces the current store contents.")
    p_demo.set_defaults(func=cmd_demo)

    return parser


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    # config set requires key + value; argparse can't express it, so check.
    if getattr(args, "command", None) == "config" and \
            getattr(args, "action", None) == "set" and \
            (not args.key or args.value is None):
        parser.error("config set requires a KEY and a VALUE")
    try:
        return args.func(args)
    except BrokenPipeError:
        return 0


if __name__ == "__main__":
    sys.exit(main())
