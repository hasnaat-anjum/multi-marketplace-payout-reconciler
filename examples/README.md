# Demo data

Realistic November 2026 sales for one seller across four marketplaces —
30 orders in total. Load it with:

```bash
python -m payout_reconciler demo
python -m payout_reconciler dashboard
python -m payout_reconciler alerts
python -m payout_reconciler report --format markdown
```

## Files

| File | Marketplace | Orders |
| --- | --- | --- |
| `ebay-payouts.csv` | eBay | 12 |
| `etsy-payments.csv` | Etsy | 8 |
| `amazon-settlement.csv` | Amazon | 6 (+ 1 payout-only row) |
| `facebook-payouts.csv` | Facebook Marketplace | 4 |

## Deliberate discrepancies (so the demo is interesting)

| # | Type | Where | Detail |
| --- | --- | --- | --- |
| 1 | Order never paid | eBay `EB-1012` | Gaming Monitor, $180.00 gross — no payout at all |
| 2 | Order never paid | Etsy `ET-2008` | Custom Pet Portrait, $150.00 gross — no payout at all |
| 3 | Short payment | Etsy `ET-2005` | Paid $73.65 against an expected net of $78.65 — short $5.00 |
| 4 | Fee mismatch | Etsy `ET-2007` | Fees charged $9.50 vs expected $5.70 (6.5% + $0.50 on $80.00) — $3.80 overcharged |
| 5 | Duplicate payout | eBay `EB-PAY-1009` | Same date (2026-11-14) and amount ($74.86) as `EB-PAY-1008` — the same money twice |
| 6 | Late payout | eBay `EB-1011` | Sold 2026-11-02, paid 2026-11-20 — 18 days (limit 14) |
| 7 | Payout with no order | Amazon `AM-SET-3999` | $18.25 arrived 2026-11-22 with no matching order |

## Verified demo totals (hand-checked)

- Total gross sales: **$3,116.49**
- Total marketplace fees (actual): **$411.69**
- Total shipping: **$162.40**
- Net profit: **$2,542.40**
- Payouts received: **$2,282.85**
- Expected net (all orders): **$2,546.20**
- Payout coverage: **89.7%** (payouts received ÷ expected net)
- Discrepancies: **7** (2 unpaid orders, 1 short payment, 1 fee mismatch,
  1 duplicate payout, 1 late payout, 1 unmatched payout)

See `demo-report.md` — the full report produced by running the tool on
this dataset.
