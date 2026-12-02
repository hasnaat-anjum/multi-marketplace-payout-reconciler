"""Reporting: monthly P&L, tax summaries and report renderers.

Reports are computed from the store (not from a single import), so they
always reflect the seller's full history.  Every renderer works from the
same numbers; only the presentation differs:

* terminal -- plain-text tables for the console,
* markdown -- a ``.md`` report,
* json -- machine-readable data,
* csv -- the monthly per-channel P&L as rows,
* html -- a self-contained page with inline SVG bar charts (no JavaScript,
  no external files, so it can be emailed or archived as-is).
"""

from __future__ import annotations

import csv
import html
import io
import json
from collections import defaultdict

from .money import cents_to_dollars, days_between, format_money

# Colours for the HTML chart, one per marketplace.
CHANNEL_COLOURS = {
    "ebay": "#e53238",
    "etsy": "#f1641e",
    "amazon": "#ff9900",
    "facebook": "#1877f2",
    "depop": "#ff2300",
    "mercari": "#4a90d9",
    "poshmark": "#7a3e9d",
}
DEFAULT_COLOUR = "#555555"


# -- core calculations ----------------------------------------------------

def monthly_pnl(orders, payouts, month: str | None = None) -> dict:
    """Monthly P&L per channel and blended.

    ``month`` optionally limits to one ``YYYY-MM``.  Returns::

        {"months": {"2026-11": {"channels": {...}, "blended": {...}}},
         "blended": {...}}   # totals across all months in scope
    """
    per_month = defaultdict(lambda: defaultdict(
        lambda: {"gross_cents": 0, "fees_cents": 0, "shipping_cents": 0,
                 "refunds_cents": 0, "orders": 0, "payouts_cents": 0,
                 "expected_net_cents": 0}))
    for order in orders:
        order_month = (order.order_date or "")[:7]
        if month and order_month != month:
            continue
        row = per_month[order_month][order.marketplace]
        row["gross_cents"] += order.gross_cents
        row["fees_cents"] += order.fees_cents
        row["shipping_cents"] += order.shipping_cents
        row["refunds_cents"] += order.refunded_cents
        row["orders"] += 1
        row["expected_net_cents"] += order.expected_net_cents
    for payout in payouts:
        payout_month = (payout.payout_date or "")[:7]
        if month and payout_month != month:
            continue
        row = per_month[payout_month][payout.marketplace]
        row["payouts_cents"] += payout.amount_cents

    months = {}
    for month_key in sorted(per_month):
        channels = {}
        blended = {"gross_cents": 0, "fees_cents": 0, "shipping_cents": 0,
                   "refunds_cents": 0, "orders": 0, "payouts_cents": 0,
                   "expected_net_cents": 0}
        for channel in sorted(per_month[month_key]):
            row = dict(per_month[month_key][channel])
            row["net_cents"] = (row["gross_cents"] - row["fees_cents"]
                                - row["shipping_cents"] - row["refunds_cents"])
            expected = row["expected_net_cents"]
            row["coverage_pct"] = (
                round(row["payouts_cents"] / expected * 100, 1)
                if expected else 0.0)
            channels[channel] = row
            for key in blended:
                blended[key] += row[key]
        blended["net_cents"] = (blended["gross_cents"] - blended["fees_cents"]
                                - blended["shipping_cents"]
                                - blended["refunds_cents"])
        expected = blended["expected_net_cents"]
        blended["coverage_pct"] = (
            round(blended["payouts_cents"] / expected * 100, 1)
            if expected else 0.0)
        months[month_key] = {"channels": channels, "blended": blended}

    grand = {"gross_cents": 0, "fees_cents": 0, "shipping_cents": 0,
             "refunds_cents": 0, "orders": 0, "payouts_cents": 0,
             "expected_net_cents": 0}
    for month_data in months.values():
        for key in grand:
            grand[key] += month_data["blended"][key]
    grand["net_cents"] = (grand["gross_cents"] - grand["fees_cents"]
                          - grand["shipping_cents"] - grand["refunds_cents"])
    expected = grand["expected_net_cents"]
    grand["coverage_pct"] = (
        round(grand["payouts_cents"] / expected * 100, 1) if expected else 0.0)
    return {"months": months, "blended": grand}


def tax_summary(orders, year: str) -> dict:
    """Annual totals per marketplace, plus the 1099-K informational note."""
    per_channel = defaultdict(
        lambda: {"gross_cents": 0, "fees_cents": 0, "net_cents": 0,
                 "orders": 0})
    for order in orders:
        if (order.order_date or "")[:4] != str(year):
            continue
        row = per_channel[order.marketplace]
        row["gross_cents"] += order.gross_cents
        row["fees_cents"] += order.fees_cents
        row["net_cents"] += (order.gross_cents - order.fees_cents
                             - order.shipping_cents - order.refunded_cents)
        row["orders"] += 1
    total_gross = sum(r["gross_cents"] for r in per_channel.values())
    total_fees = sum(r["fees_cents"] for r in per_channel.values())
    total_net = sum(r["net_cents"] for r in per_channel.values())
    return {
        "year": str(year),
        "channels": dict(sorted(per_channel.items())),
        "total_gross_cents": total_gross,
        "total_fees_cents": total_fees,
        "total_net_cents": total_net,
        "note_1099k": (
            "1099-K note (US, informational only): marketplaces generally "
            "report gross payments on Form 1099-K when a seller's gross "
            "payments reach $600 in a calendar year. This summary shows "
            "gross sales per marketplace; it is not tax advice and does "
            "not replace a 1099-K or a tax professional."),
    }


def payout_timeliness(orders) -> dict:
    """Average days from sale to payout, per marketplace and overall."""
    per_channel = defaultdict(list)
    all_days = []
    for order in orders:
        if not order.order_date or not order.payout_date:
            continue
        gap = days_between(order.order_date, order.payout_date)
        if gap is None or gap < 0:
            continue
        per_channel[order.marketplace].append(gap)
        all_days.append(gap)
    result = {}
    for channel in sorted(per_channel):
        days = per_channel[channel]
        result[channel] = {
            "orders": len(days),
            "avg_days": round(sum(days) / len(days), 1),
            "max_days": max(days),
        }
    if all_days:
        result["_overall"] = {
            "orders": len(all_days),
            "avg_days": round(sum(all_days) / len(all_days), 1),
            "max_days": max(all_days),
        }
    return result


# -- renderers ------------------------------------------------------------

def _pnl_row_cells(row: dict, symbol: str) -> list:
    return [
        format_money(row["gross_cents"], symbol),
        format_money(row["fees_cents"], symbol),
        format_money(row["shipping_cents"], symbol),
        format_money(row["refunds_cents"], symbol),
        format_money(row["net_cents"], symbol),
        format_money(row["payouts_cents"], symbol),
        f"{row['coverage_pct']:.1f}%",
    ]


def render_terminal(pnl: dict, reconciliation, symbol: str = "$") -> str:
    """Plain-text P&L + reconciliation summary for the console."""
    lines = ["MULTI-MARKETPLACE PAYOUT REPORT", "=" * 32, ""]
    blended = pnl["blended"]
    lines.append("BLENDED TOTALS (ALL MONTHS IN SCOPE)")
    lines.append(f"  Gross sales:      {format_money(blended['gross_cents'], symbol)}")
    lines.append(f"  Marketplace fees: {format_money(blended['fees_cents'], symbol)}")
    lines.append(f"  Shipping:         {format_money(blended['shipping_cents'], symbol)}")
    lines.append(f"  Refunds:          {format_money(blended['refunds_cents'], symbol)}")
    lines.append(f"  Net profit:       {format_money(blended['net_cents'], symbol)}")
    lines.append(f"  Payouts received: {format_money(blended['payouts_cents'], symbol)}")
    lines.append(f"  Payout coverage:  {blended['coverage_pct']:.1f}%")
    lines.append(f"  Orders:           {blended['orders']}")
    lines.append("")
    for month_key in sorted(pnl["months"]):
        lines.append(f"MONTH {month_key}")
        header = (f"  {'Channel':<10} {'Gross':>11} {'Fees':>11} "
                  f"{'Shipping':>11} {'Refunds':>10} {'Net':>11} "
                  f"{'Payouts':>11} {'Cover':>7}")
        lines.append(header)
        for channel, row in pnl["months"][month_key]["channels"].items():
            cells = _pnl_row_cells(row, symbol)
            lines.append(
                f"  {channel:<10} {cells[0]:>11} {cells[1]:>11} "
                f"{cells[2]:>11} {cells[3]:>10} {cells[4]:>11} "
                f"{cells[5]:>11} {cells[6]:>7}")
        brow = pnl["months"][month_key]["blended"]
        bcells = _pnl_row_cells(brow, symbol)
        lines.append(
            f"  {'TOTAL':<10} {bcells[0]:>11} {bcells[1]:>11} "
            f"{bcells[2]:>11} {bcells[3]:>10} {bcells[4]:>11} "
            f"{bcells[5]:>11} {bcells[6]:>7}")
        lines.append("")
    summary = reconciliation.summary
    lines.append("RECONCILIATION")
    lines.append(f"  Orders: {summary['total_orders']} "
                 f"({summary['matched_orders']} paid, "
                 f"{summary['partially_paid_orders']} partially paid, "
                 f"{summary['awaiting_payout_orders']} awaiting payout, "
                 f"{summary['refunded_orders']} refunded)")
    lines.append(f"  Payouts: {summary['total_payouts']} "
                 f"totalling {format_money(summary['total_payouts_cents'], symbol)}")
    lines.append(f"  Discrepancies: {summary['total_discrepancies']} "
                 f"({summary['unmatched_orders']} unpaid orders, "
                 f"{summary['short_payments']} short payments, "
                 f"{summary['fee_mismatches']} fee mismatches, "
                 f"{summary['duplicate_payouts']} duplicate payouts, "
                 f"{summary['late_payouts']} late payouts, "
                 f"{summary['unmatched_payouts']} unmatched payouts)")
    return "\n".join(lines)


def render_markdown(pnl: dict, reconciliation, symbol: str = "$") -> str:
    """Markdown version of the same report (used for the demo report)."""
    lines = ["# Multi-Marketplace Payout Report", ""]
    blended = pnl["blended"]
    lines.append("## Blended totals")
    lines.append("")
    lines.append(f"- Gross sales: **{format_money(blended['gross_cents'], symbol)}**")
    lines.append(f"- Marketplace fees: {format_money(blended['fees_cents'], symbol)}")
    lines.append(f"- Shipping: {format_money(blended['shipping_cents'], symbol)}")
    lines.append(f"- Refunds: {format_money(blended['refunds_cents'], symbol)}")
    lines.append(f"- Net profit: **{format_money(blended['net_cents'], symbol)}**")
    lines.append(f"- Payouts received: {format_money(blended['payouts_cents'], symbol)}")
    lines.append(f"- Payout coverage: {blended['coverage_pct']:.1f}%")
    lines.append(f"- Orders: {blended['orders']}")
    lines.append("")
    for month_key in sorted(pnl["months"]):
        lines.append(f"## Monthly breakdown — {month_key}")
        lines.append("")
        lines.append("| Channel | Gross | Fees | Shipping | Refunds | Net | "
                     "Payouts | Coverage |")
        lines.append("| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
        for channel, row in pnl["months"][month_key]["channels"].items():
            cells = _pnl_row_cells(row, symbol)
            lines.append(f"| {channel} | {' | '.join(cells)} |")
        brow = pnl["months"][month_key]["blended"]
        bcells = _pnl_row_cells(brow, symbol)
        lines.append(f"| **Total** | {' | '.join('**' + c + '**' for c in bcells)} |")
        lines.append("")
    summary = reconciliation.summary
    lines.append("## Reconciliation")
    lines.append("")
    lines.append(f"- Orders: {summary['total_orders']} "
                 f"({summary['matched_orders']} paid, "
                 f"{summary['partially_paid_orders']} partially paid, "
                 f"{summary['awaiting_payout_orders']} awaiting payout, "
                 f"{summary['refunded_orders']} refunded)")
    lines.append(f"- Payouts: {summary['total_payouts']} totalling "
                 f"{format_money(summary['total_payouts_cents'], symbol)}")
    lines.append(f"- Total discrepancies: {summary['total_discrepancies']}")
    lines.append("")
    lines.append("## Discrepancies")
    lines.append("")
    if reconciliation.discrepancies:
        lines.append("| Severity | Type | Marketplace | Ref | Amount | Detail |")
        lines.append("| --- | --- | --- | --- | ---: | --- |")
        for disc in reconciliation.discrepancies:
            lines.append(
                f"| {disc.severity} | {disc.kind} | {disc.marketplace} | "
                f"{disc.ref} | {format_money(disc.amount_cents, symbol)} | "
                f"{disc.message} |")
    else:
        lines.append("None — everything reconciles cleanly.")
    lines.append("")
    return "\n".join(lines)


def render_json(pnl: dict, reconciliation, symbol: str = "$") -> str:
    """Machine-readable JSON report."""
    payload = {
        "blended": pnl["blended"],
        "months": pnl["months"],
        "reconciliation_summary": reconciliation.summary,
        "discrepancies": [d.to_dict()
                          for d in reconciliation.discrepancies],
    }
    return json.dumps(payload, indent=2, sort_keys=True)


def render_csv(pnl: dict) -> str:
    """Monthly per-channel P&L as CSV rows."""
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["month", "channel", "orders", "gross", "fees",
                     "shipping", "refunds", "net_profit", "payouts_received",
                     "expected_net", "payout_coverage_pct"])
    for month_key in sorted(pnl["months"]):
        for channel, row in pnl["months"][month_key]["channels"].items():
            writer.writerow([
                month_key, channel, row["orders"],
                cents_to_dollars(row["gross_cents"]),
                cents_to_dollars(row["fees_cents"]),
                cents_to_dollars(row["shipping_cents"]),
                cents_to_dollars(row["refunds_cents"]),
                cents_to_dollars(row["net_cents"]),
                cents_to_dollars(row["payouts_cents"]),
                cents_to_dollars(row["expected_net_cents"]),
                f"{row['coverage_pct']:.1f}",
            ])
    return buffer.getvalue()


def render_html(pnl: dict, reconciliation, symbol: str = "$") -> str:
    """Self-contained HTML report with an inline SVG bar chart.

    No JavaScript and no external files: the chart is plain SVG drawn
    from the same numbers as the tables, so the file can be saved,
    emailed or archived and still render identically.
    """
    blended = pnl["blended"]
    esc = html.escape

    # SVG bar chart: gross sales per month, grouped by channel.
    months = sorted(pnl["months"])
    channels = sorted({c for m in months
                       for c in pnl["months"][m]["channels"]})
    chart_svg = ""
    if months:
        max_gross = max(
            (pnl["months"][m]["channels"].get(c, {}).get("gross_cents", 0)
             for m in months for c in channels), default=0) or 1
        width, height = 720, 260
        top, bottom = 20, 40
        group_w = width / max(len(months), 1)
        bar_w = max(8, (group_w * 0.7) / max(len(channels), 1))
        bars = []
        for i, month_key in enumerate(months):
            for j, channel in enumerate(channels):
                gross = pnl["months"][month_key]["channels"].get(
                    channel, {}).get("gross_cents", 0)
                bar_h = (gross / max_gross) * (height - top - bottom)
                x = i * group_w + (group_w - bar_w * len(channels)) / 2 \
                    + j * bar_w
                y = height - bottom - bar_h
                colour = CHANNEL_COLOURS.get(channel, DEFAULT_COLOUR)
                bars.append(
                    f'<rect x="{x:.1f}" y="{y:.1f}" width="{bar_w:.1f}" '
                    f'height="{bar_h:.1f}" fill="{colour}">'
                    f'<title>{esc(channel)} {esc(month_key)}: '
                    f'{esc(format_money(gross, symbol))}</title></rect>')
            label_x = i * group_w + group_w / 2
            bars.append(
                f'<text x="{label_x:.1f}" y="{height - 12}" '
                f'text-anchor="middle" font-size="12">{esc(month_key)}</text>')
        legend = "".join(
            f'<span style="display:inline-block;margin-right:14px">'
            f'<span style="display:inline-block;width:12px;height:12px;'
            f'background:{CHANNEL_COLOURS.get(c, DEFAULT_COLOUR)}"></span> '
            f'{esc(c)}</span>' for c in channels)
        chart_svg = (
            f'<svg width="{width}" height="{height}" '
            f'viewBox="0 0 {width} {height}" role="img" '
            f'aria-label="Gross sales per month by marketplace">'
            + "".join(bars) +
            f'<line x1="0" y1="{height - bottom}" x2="{width}" '
            f'y2="{height - bottom}" stroke="#999"/></svg>'
            f'<p>{legend}</p>')

    rows = ""
    for month_key in months:
        for channel, row in pnl["months"][month_key]["channels"].items():
            cells = _pnl_row_cells(row, symbol)
            rows += ("<tr>" + "".join(
                f"<td>{esc(c)}</td>" for c in
                [month_key, channel] + cells) + "</tr>")
    summary = reconciliation.summary
    disc_rows = ""
    for disc in reconciliation.discrepancies:
        disc_rows += (
            f"<tr><td>{esc(disc.severity)}</td><td>{esc(disc.kind)}</td>"
            f"<td>{esc(disc.marketplace)}</td><td>{esc(disc.ref)}</td>"
            f"<td>{esc(format_money(disc.amount_cents, symbol))}</td>"
            f"<td>{esc(disc.message)}</td></tr>")
    if not disc_rows:
        disc_rows = ('<tr><td colspan="6">None -- everything reconciles '
                     'cleanly.</td></tr>')

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Multi-Marketplace Payout Report</title>
<style>
body {{ font-family: system-ui, sans-serif; max-width: 900px; margin: 2em auto; padding: 0 1em; color: #222; }}
table {{ border-collapse: collapse; width: 100%; margin: 1em 0; }}
th, td {{ border: 1px solid #ccc; padding: 6px 10px; text-align: right; }}
th:first-child, td:first-child, td:nth-child(2) {{ text-align: left; }}
th {{ background: #f0f0f0; }}
</style>
</head>
<body>
<h1>Multi-Marketplace Payout Report</h1>
<h2>Blended totals</h2>
<ul>
<li>Gross sales: <strong>{esc(format_money(blended['gross_cents'], symbol))}</strong></li>
<li>Marketplace fees: {esc(format_money(blended['fees_cents'], symbol))}</li>
<li>Shipping: {esc(format_money(blended['shipping_cents'], symbol))}</li>
<li>Refunds: {esc(format_money(blended['refunds_cents'], symbol))}</li>
<li>Net profit: <strong>{esc(format_money(blended['net_cents'], symbol))}</strong></li>
<li>Payouts received: {esc(format_money(blended['payouts_cents'], symbol))}</li>
<li>Payout coverage: {blended['coverage_pct']:.1f}%</li>
<li>Orders: {blended['orders']}</li>
</ul>
<h2>Gross sales by month</h2>
{chart_svg}
<h2>Monthly breakdown</h2>
<table>
<tr><th>Month</th><th>Channel</th><th>Gross</th><th>Fees</th><th>Shipping</th><th>Refunds</th><th>Net</th><th>Payouts</th><th>Coverage</th></tr>
{rows}
</table>
<h2>Reconciliation</h2>
<p>Orders: {summary['total_orders']} ({summary['matched_orders']} paid, {summary['partially_paid_orders']} partially paid, {summary['awaiting_payout_orders']} awaiting payout, {summary['refunded_orders']} refunded). Payouts: {summary['total_payouts']} totalling {esc(format_money(summary['total_payouts_cents'], symbol))}. Discrepancies: {summary['total_discrepancies']}.</p>
<h2>Discrepancies</h2>
<table>
<tr><th>Severity</th><th>Type</th><th>Marketplace</th><th>Ref</th><th>Amount</th><th>Detail</th></tr>
{disc_rows}
</table>
</body>
</html>
"""
