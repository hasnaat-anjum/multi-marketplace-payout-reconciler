# Multi-Marketplace Payout Report

## Blended totals

- Gross sales: **$3,116.49**
- Marketplace fees: $411.69
- Shipping: $162.40
- Refunds: $0.00
- Net profit: **$2,542.40**
- Payouts received: $2,282.85
- Payout coverage: 89.7%
- Orders: 30

## Monthly breakdown — 2026-11

| Channel | Gross | Fees | Shipping | Refunds | Net | Payouts | Coverage |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| amazon | $631.49 | $123.28 | $0.00 | $0.00 | $508.21 | $526.46 | 103.6% |
| ebay | $1,555.00 | $209.65 | $101.20 | $0.00 | $1,244.15 | $1,099.30 | 88.4% |
| etsy | $630.00 | $48.76 | $39.20 | $0.00 | $542.04 | $409.09 | 74.9% |
| facebook | $300.00 | $30.00 | $22.00 | $0.00 | $248.00 | $248.00 | 100.0% |
| **Total** | **$3,116.49** | **$411.69** | **$162.40** | **$0.00** | **$2,542.40** | **$2,282.85** | **89.7%** |

## Reconciliation

- Orders: 30 (27 paid, 1 partially paid, 2 awaiting payout, 0 refunded)
- Payouts: 29 totalling $2,282.85
- Total discrepancies: 7

## Discrepancies

| Severity | Type | Marketplace | Ref | Amount | Detail |
| --- | --- | --- | --- | ---: | --- |
| critical | unmatched_order | ebay | EB-1012 | $144.85 | Order sold 2026-11-15 for $180.00 but no payout received; expected net $144.85 is missing |
| critical | unmatched_order | etsy | ET-2008 | $131.75 | Order sold 2026-11-17 for $150.00 but no payout received; expected net $131.75 is missing |
| critical | duplicate_payout | ebay | EB-PAY-1009 | $74.86 | Payout EB-PAY-1009 for $74.86 on 2026-11-14 duplicates EB-PAY-1008; the same money appears to have been paid twice |
| critical | short_payment | etsy | ET-2005 | $5.00 | Paid $73.65 but expected net is $78.65; short by $5.00 |
| warning | late_payout | ebay | EB-1011 | $39.07 | Payout arrived 18 days after the sale (limit 14 days) via EB-PAY-1011 |
| warning | unmatched_payout | amazon | AM-SET-3999 | $18.25 | Payout of $18.25 on 2026-11-22 has no matching order; money arrived with nothing to reconcile it against |
| warning | fee_mismatch | etsy | ET-2007 | $3.80 | Fees charged $9.50 vs expected $5.70 ($3.80 overcharged) |
