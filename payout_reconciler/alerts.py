"""Alerts: severity-ranked list of everything needing attention.

Alerts are built from a :class:`payout_reconciler.reconcile.Reconciliation`
and sorted critical first, then warning, then info; within a severity the
largest dollar amount comes first, so the most expensive problem is
always at the top.
"""

from __future__ import annotations

from dataclasses import dataclass

from .money import format_money
from .reconcile import SEVERITY_RANK

KIND_TITLES = {
    "unmatched_order": "Order never paid",
    "short_payment": "Short payment",
    "duplicate_payout": "Duplicate payout",
    "fee_mismatch": "Fee mismatch",
    "late_payout": "Late payout",
    "unmatched_payout": "Payout with no order",
    "overpayment": "Overpayment",
}


@dataclass
class Alert:
    severity: str
    kind: str
    title: str
    message: str
    amount_cents: int
    marketplace: str
    ref: str

    def to_dict(self) -> dict:
        return {
            "severity": self.severity,
            "kind": self.kind,
            "title": self.title,
            "message": self.message,
            "amount_cents": self.amount_cents,
            "amount": format_money(self.amount_cents),
            "marketplace": self.marketplace,
            "ref": self.ref,
        }


def build_alerts(reconciliation, symbol: str = "$") -> list:
    """Build the severity-ranked alert list for a reconciliation."""
    alerts = []
    for disc in reconciliation.discrepancies:
        alerts.append(Alert(
            severity=disc.severity,
            kind=disc.kind,
            title=KIND_TITLES.get(disc.kind, disc.kind.replace("_", " ").title()),
            message=disc.message,
            amount_cents=disc.amount_cents,
            marketplace=disc.marketplace,
            ref=disc.ref,
        ))
    alerts.sort(key=lambda a: (SEVERITY_RANK[a.severity], -a.amount_cents))
    return alerts


def format_alerts(alerts: list, symbol: str = "$") -> str:
    """Render alerts as plain text for the terminal."""
    if not alerts:
        return "No alerts -- everything reconciles cleanly."
    lines = []
    for alert in alerts:
        lines.append(
            f"[{alert.severity.upper():8}] {alert.title} -- "
            f"{alert.marketplace} {alert.ref} -- "
            f"{format_money(alert.amount_cents, symbol)}")
        lines.append(f"           {alert.message}")
    return "\n".join(lines)
