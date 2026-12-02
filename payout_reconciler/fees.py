"""Marketplace fee tables and the fee engine.

Each marketplace charges a percentage of the gross sale plus a fixed
per-order fee.  The tables below are the published standard rates as of
late 2026; every rate is editable through ``config`` (see
:mod:`payout_reconciler.config`) so the tool stays correct when a
marketplace changes its fees.

The fee engine computes the *expected* fee for an order from its gross
sale.  Reconciliation compares the expected fee with the fee the
marketplace actually charged and flags a mismatch when the difference is
larger than the configured threshold (default $1.00).
"""

from __future__ import annotations

from decimal import Decimal

from .money import percentage_of

# Published standard rates, late 2026.  "pct" is a percentage (13.25 means
# 13.25%); "fixed_cents" is the flat per-order fee in cents.  For Etsy the
# $0.50 fixed fee is $0.30 payment processing + $0.20 listing fee.
DEFAULT_FEE_TABLES = {
    "ebay": {
        "pct": "13.25",
        "fixed_cents": 30,
        "description": "eBay final value fee: 13.25% + $0.30 per order",
    },
    "etsy": {
        "pct": "6.5",
        "fixed_cents": 50,
        "description": "Etsy: 6.5% transaction + $0.30 payment processing "
                       "+ $0.20 listing fee",
    },
    "amazon": {
        "pct": "15",
        "fixed_cents": 30,
        "description": "Amazon: 15% referral fee + $0.30 "
                       "(FBA fees are added separately)",
    },
    "facebook": {
        "pct": "10",
        "fixed_cents": 0,
        "description": "Facebook Marketplace: 10% selling fee",
    },
    "depop": {
        "pct": "10",
        "fixed_cents": 0,
        "description": "Depop: 10% + payment processing fee (varies)",
    },
    "mercari": {
        "pct": "0",
        "fixed_cents": 0,
        "description": "Mercari: fees vary by category -- set your rate "
                       "with `config set fees.mercari.pct <rate>`",
    },
    "poshmark": {
        "pct": "20",
        "fixed_cents": 0,
        "description": "Poshmark: 20% flat selling fee",
    },
}


def normalise_marketplace(name: str) -> str:
    """Normalise a marketplace name to a fee-table key (e.g. 'eBay'->'ebay')."""
    if not name:
        return ""
    key = name.strip().lower().replace(" ", "").replace("_", "")
    aliases = {
        "facebookmarketplace": "facebook",
        "fb": "facebook",
        "fbmarketplace": "facebook",
        "amazonmarketplace": "amazon",
        "ebaycom": "ebay",
        "etsycom": "etsy",
    }
    return aliases.get(key, key)


def get_fee_table(marketplace: str, tables: dict | None = None) -> dict | None:
    """Return the fee table for a marketplace, or ``None`` if unknown."""
    tables = tables or DEFAULT_FEE_TABLES
    return tables.get(normalise_marketplace(marketplace))


def expected_fee_cents(marketplace: str, gross_cents: int,
                       fba_cents: int = 0,
                       tables: dict | None = None) -> int | None:
    """Expected marketplace fee in cents for a sale of ``gross_cents``.

    Returns ``None`` for an unknown marketplace (no fee table), so the
    caller can skip the fee-mismatch check instead of guessing.
    """
    table = get_fee_table(marketplace, tables)
    if table is None:
        return None
    pct = Decimal(str(table.get("pct", "0")))
    fixed = int(table.get("fixed_cents", 0))
    fee = percentage_of(gross_cents, pct) + fixed
    # Amazon FBA fees are a real per-order cost on top of the referral fee.
    if normalise_marketplace(marketplace) == "amazon":
        fee += int(fba_cents or 0)
    return fee


def expected_net_cents(marketplace: str, gross_cents: int,
                       shipping_cents: int = 0, fba_cents: int = 0,
                       tables: dict | None = None) -> int | None:
    """What the seller should receive: gross - expected fees - shipping.

    Tax collected is excluded: it is passed through to the tax authority
    and is not the seller's money.  Returns ``None`` for unknown
    marketplaces.
    """
    fee = expected_fee_cents(marketplace, gross_cents, fba_cents, tables)
    if fee is None:
        return None
    return gross_cents - fee - int(shipping_cents or 0)


def list_marketplaces(tables: dict | None = None) -> list:
    """Marketplace keys with a fee table, in a stable order."""
    tables = tables or DEFAULT_FEE_TABLES
    return sorted(tables.keys())
