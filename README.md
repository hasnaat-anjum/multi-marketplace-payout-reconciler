# Multi-Marketplace Payout Reconciler

Reconcile payouts from **eBay, Etsy, Amazon, Facebook Marketplace, Depop,
Mercari and Poshmark** against your orders and fees — free, local, and open
source. No subscriptions, no uploads, no spreadsheets.

## The problem

If you sell on more than one marketplace, your money arrives in scattered
weekly payouts, each with its own fees, delays and settlement format.
Sellers usually reconcile all of it by hand in spreadsheets — or pay
$19–49/month for accounting SaaS like A2X or Link My Books. There is no
free, local, open-source tool that imports marketplace payout reports,
matches them against orders, and tells you exactly what is missing,
short, late or double-paid.

This tool is that gap filled: point it at your payout CSVs and it tells
you, in plain language with exact dollar amounts, where every cent is.

## What it does

- **Imports** eBay payout reports, Etsy payment-account CSVs, Amazon
  settlement reports, Facebook Marketplace payouts, and any generic CSV —
  with header-alias matching (renamed or reordered columns still work)
  and per-row error tolerance (bad rows are skipped and reported, never
  fatal). The marketplace is auto-detected from the headers, or forced
  with `--marketplace`.
- **Reconciles** payouts to orders by payout reference, falling back to
  amount + date-window matching, and flags seven discrepancy types:
  unpaid orders, short payments, fee mismatches, duplicate payouts, late
  payouts, unmatched payouts, and overpayments.
- **Checks fees** against a built-in fee table (eBay 13.25% + $0.30,
  Etsy 6.5% + $0.50, Amazon 15% + $0.30, Facebook 10%, Depop 10%,
  Poshmark 20%, Mercari variable) — every rate is editable via `config`.
- **Monthly P&L** per channel and blended: gross sales, marketplace fees,
  shipping, refunds, net profit, and payout coverage %.
- **Tax-ready summary**: annual totals per marketplace with a 1099-K
  informational note (US $600 threshold) and CSV export.
- **Alerts**: severity-ranked (critical / warning / info), largest
  amounts first, with exact dollar figures.
- **Dashboard**: totals, per-channel table, payout timeliness (average
  days sale → payout per channel), and the worst discrepancies first.
- **Reports** in terminal, Markdown, JSON, CSV, and self-contained HTML
  (inline SVG bar charts — no JavaScript, no external files).
- **Persistent store**: an atomic JSON file with a `.bak` backup and a
  full import history; re-importing the same file never double-counts
  (dedup on order id + payout id).

## Who it helps

Multi-marketplace sellers, eBay/Etsy/Amazon sellers, freelancers who
resell, and small business owners who want to know — without paying for
accounting software — whether they actually got paid for everything they
sold, and whether the fees charged match the published rates.

## Requirements

- Python 3.10+ — **standard library only, no dependencies to install.**

## Installation

```bash
git clone https://github.com/hasnaat-anjum/multi-marketplace-payout-reconciler.git
cd multi-marketplace-payout-reconciler
python3 -m payout_reconciler --help
```

## How to use

```bash
# 1. Import your payout CSVs (marketplace auto-detected from headers)
python3 -m payout_reconciler import ~/Downloads/ebay-payouts.csv
python3 -m payout_reconciler import ~/Downloads/etsy-payments.csv
python3 -m payout_reconciler import ~/Downloads/amazon-settlement.csv

# 2. Reconcile and see what is wrong
python3 -m payout_reconciler reconcile --verbose
python3 -m payout_reconciler alerts

# 3. See the big picture
python3 -m payout_reconciler dashboard

# 4. Reports (terminal, markdown, JSON, CSV or HTML)
python3 -m payout_reconciler report --format markdown --output report.md
python3 -m payout_reconciler report --format html --output report.html
python3 -m payout_reconciler report --month 2026-11

# 5. Tax summary for the year (with optional CSV export)
python3 -m payout_reconciler tax --year 2026 --export tax-2026.csv

# 6. Tune the settings (fees, thresholds, currency symbol)
python3 -m payout_reconciler config show
python3 -m payout_reconciler config set late_payout_days 21
python3 -m payout_reconciler config set fees.mercari.pct 8.5
```

Your data lives in `~/.payout_reconciler/store.json` by default; pass
`--store <path>` before the subcommand to use a different file.

## Demo

Try it immediately with the built-in demo dataset — 30 realistic orders
across eBay, Etsy, Amazon and Facebook Marketplace in November 2026,
with 7 deliberate discrepancies:

```bash
python3 -m payout_reconciler demo
python3 -m payout_reconciler dashboard
python3 -m payout_reconciler alerts
python3 -m payout_reconciler report --format markdown
```

Demo totals (verified by hand): gross sales **$3,116.49**, fees
**$411.69**, shipping **$162.40**, net profit **$2,542.40**, payouts
received **$2,282.85** (89.7% of the $2,546.20 expected net). The 7
discrepancies are 2 unpaid orders ($144.85 + $131.75), 1 short payment
($5.00), 1 fee mismatch ($3.80 overcharged), 1 duplicate payout
($74.86), 1 late payout (18 days), and 1 unmatched payout ($18.25).
See [`examples/demo-report.md`](examples/demo-report.md) for the full
generated report, and [`examples/README.md`](examples/README.md) for the
demo data notes.

## How reconciliation works

1. **Match by payout reference** — each order's payout id is linked to
   its payout record.
2. **Fallback matching** — an order with no reference is matched to an
   unmatched payout whose amount equals the order's expected net and
   whose date falls within 30 days of the sale.
3. **Check the money** — expected net = gross − expected fees (from the
   fee table) − shipping. Paid less than expected (beyond a $0.50
   tolerance) is a short payment; fees differing from expected by more
   than $1.00 are a fee mismatch.
4. **Check the timing** — a payout arriving more than 14 days after the
   sale (configurable) is late.
5. **Check for duplicates** — two payouts on the same day for the same
   amount from the same marketplace are flagged as a likely double
   payment; money with no order behind it is an unmatched payout.

All money is integer cents throughout — no float arithmetic anywhere —
so totals are exact to the cent.

## Project structure

```
payout_reconciler/
├── __init__.py      package version
├── __main__.py      python -m payout_reconciler entry point
├── cli.py           argparse CLI: import, reconcile, dashboard,
│                    report, alerts, tax, config, demo
├── money.py         integer-cents parsing, formatting, percentages
├── models.py        Order and Payout dataclasses
├── fees.py          marketplace fee tables + fee engine
├── importers.py     CSV importers, header aliases, auto-detection
├── reconcile.py     matching engine + discrepancy flags
├── reports.py       monthly P&L, tax summary, 5 report renderers
├── alerts.py        severity-ranked alerts
├── store.py         atomic JSON store with .bak backup + dedup
└── config.py        defaults + show/set overrides
tests/               118-test unittest suite (run_tests.py)
examples/            demo CSVs + generated demo report
```

## Running the tests

```bash
python3 run_tests.py
# or
python3 -m unittest discover -s tests -v
```

118 tests covering money math (cents, eBay 13.25% + $0.30), CSV
importers (header aliases, bad-row tolerance, dedup), the matching
engine (exact, amount+date, duplicate detection), every reconciliation
flag, P&L totals, tax summaries, alerts, store atomicity/backup, and
the CLI end to end.

## Technologies

- Python 3.10+ standard library only (`argparse`, `csv`, `json`,
  `decimal`, `dataclasses`, `unittest`) — nothing to install, nothing
  to break on upgrade.
- Data stored as plain JSON, so your history is always readable and
  portable.

## License

MIT — see [LICENSE](LICENSE).
