"""Data models: Order and Payout.

An :class:`Order` is one sale on one marketplace.  A :class:`Payout` is one
chunk of money a marketplace sent the seller; several orders usually share
a single payout (a weekly settlement), so orders link to payouts by
``payout_id`` and each order also records the exact amount paid out for
that order (``paid_cents``) as shown on the marketplace report.

All money fields are integer cents -- see :mod:`payout_reconciler.money`.
"""

from __future__ import annotations

from dataclasses import dataclass, field

# Order statuses
ORDER_AWAITING = "awaiting_payout"
ORDER_PAID = "paid"
ORDER_PARTIAL = "partially_paid"
ORDER_REFUNDED = "refunded"

# Payout statuses
PAYOUT_MATCHED = "matched"
PAYOUT_UNMATCHED = "unmatched"
PAYOUT_PARTIAL = "partial"


@dataclass
class Order:
    """One sale on one marketplace."""

    order_id: str
    marketplace: str
    order_date: str = ""          # ISO date, e.g. "2026-11-02"
    title: str = ""
    gross_cents: int = 0          # what the buyer paid (before fees)
    fees_cents: int = 0           # actual marketplace fees charged
    shipping_cents: int = 0       # shipping cost the seller paid
    tax_cents: int = 0            # sales tax collected (passed through)
    fba_cents: int = 0            # Amazon FBA fees, if any (also in fees_cents)
    refunded_cents: int = 0       # amount refunded to the buyer
    payout_id: str = ""           # payout/settlement this order belongs to
    payout_date: str = ""         # when the payout for this order arrived
    paid_cents: int = 0           # amount actually paid out for this order
    expected_net_cents: int = 0   # gross - expected fees - shipping
    status: str = ORDER_AWAITING
    matched_via: str = ""         # "payout_id" or "amount_date" (fallback)

    def key(self):
        """Dedup key: the same order must never be counted twice."""
        return (self.marketplace.strip().lower(), self.order_id.strip())

    def to_dict(self) -> dict:
        return {
            "order_id": self.order_id,
            "marketplace": self.marketplace,
            "order_date": self.order_date,
            "title": self.title,
            "gross_cents": self.gross_cents,
            "fees_cents": self.fees_cents,
            "shipping_cents": self.shipping_cents,
            "tax_cents": self.tax_cents,
            "fba_cents": self.fba_cents,
            "refunded_cents": self.refunded_cents,
            "payout_id": self.payout_id,
            "payout_date": self.payout_date,
            "paid_cents": self.paid_cents,
            "expected_net_cents": self.expected_net_cents,
            "status": self.status,
            "matched_via": self.matched_via,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Order":
        known = {f for f in cls.__dataclass_fields__}
        clean = {k: v for k, v in data.items() if k in known}
        return cls(**clean)


@dataclass
class Payout:
    """One payout (settlement) received from a marketplace."""

    payout_id: str
    marketplace: str
    payout_date: str = ""         # ISO date the money arrived
    amount_cents: int = 0
    period_start: str = ""        # earliest order date covered
    period_end: str = ""          # latest order date covered
    status: str = PAYOUT_UNMATCHED
    order_ids: list = field(default_factory=list)

    def key(self):
        """Dedup key for re-imports: same payout, same amount, same date."""
        return (
            self.marketplace.strip().lower(),
            self.payout_id.strip(),
            self.amount_cents,
            self.payout_date,
        )

    def to_dict(self) -> dict:
        return {
            "payout_id": self.payout_id,
            "marketplace": self.marketplace,
            "payout_date": self.payout_date,
            "amount_cents": self.amount_cents,
            "period_start": self.period_start,
            "period_end": self.period_end,
            "status": self.status,
            "order_ids": list(self.order_ids),
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Payout":
        known = {f for f in cls.__dataclass_fields__}
        clean = {k: v for k, v in data.items() if k in known}
        return cls(**clean)
