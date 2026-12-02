"""Configuration.

Defaults live here; overrides are stored inside the JSON store (see
:mod:`payout_reconciler.store`) so a seller's fee rates and thresholds
travel with their data.  The ``config`` CLI subcommand shows and edits
them with dotted keys, for example::

    payout-reconciler config set late_payout_days 21
    payout-reconciler config set fees.ebay.pct 13.0
    payout-reconciler config set fees.mercari.pct 8.5
"""

from __future__ import annotations

import copy

from .fees import DEFAULT_FEE_TABLES
from .money import cents_to_dollars

DEFAULT_CONFIG = {
    # Symbol used when formatting money in reports.
    "currency_symbol": "$",
    # A payout arriving more than this many days after the sale is "late".
    "late_payout_days": 14,
    # Fee mismatches smaller than this (cents) are rounding noise, not flags.
    "fee_mismatch_threshold_cents": 100,
    # Short payments smaller than this (cents) are rounding noise.
    "short_payment_tolerance_cents": 50,
    # Fallback matching: a payout within this many days of a sale, for the
    # exact expected-net amount, is treated as that order's payout.
    "match_window_days": 30,
    # Per-marketplace fee tables (see fees.py for the defaults).
    "fee_tables": copy.deepcopy(DEFAULT_FEE_TABLES),
}

# Keys the user may set, with the type each one expects.
SETTABLE_KEYS = {
    "currency_symbol": str,
    "late_payout_days": int,
    "fee_mismatch_threshold_cents": int,
    "short_payment_tolerance_cents": int,
    "match_window_days": int,
}


def default_config() -> dict:
    """A fresh deep copy of the defaults."""
    return copy.deepcopy(DEFAULT_CONFIG)


def effective_config(store) -> dict:
    """Defaults merged with whatever the store has saved (stored wins)."""
    config = default_config()
    saved = store.data.get("config", {}) or {}
    _deep_merge(config, saved)
    return config


def _deep_merge(base: dict, override: dict) -> None:
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            _deep_merge(base[key], value)
        else:
            base[key] = value


def _coerce(key: str, raw_value: str):
    """Convert a CLI string to the right type for a config key."""
    if key in SETTABLE_KEYS:
        kind = SETTABLE_KEYS[key]
        if kind is int:
            return int(raw_value)
        return str(raw_value)
    # Fee-table keys: fees.<marketplace>.pct / fees.<marketplace>.fixed_cents
    parts = key.split(".")
    if len(parts) == 3 and parts[0] in ("fees", "fee_tables"):
        if parts[2] == "pct":
            return str(raw_value)  # kept as a string for exact Decimal math
        if parts[2] == "fixed_cents":
            return int(raw_value)
    raise ValueError(f"Unknown or read-only config key: {key!r}")


def set_config_value(store, key: str, raw_value: str):
    """Set one config value in the store; returns (key, old, new).

    Accepted keys: the plain settings in :data:`SETTABLE_KEYS` plus
    ``fees.<marketplace>.pct`` and ``fees.<marketplace>.fixed_cents``.
    """
    parts = key.split(".")
    config = effective_config(store)
    value = _coerce(key, raw_value)

    if len(parts) == 3 and parts[0] in ("fees", "fee_tables"):
        _, marketplace, field = parts
        tables = config.setdefault("fee_tables", {})
        table = tables.setdefault(
            marketplace, {"pct": "0", "fixed_cents": 0,
                          "description": f"Custom rate for {marketplace}"})
        old = table.get(field)
        table[field] = value
        store.data.setdefault("config", {})["fee_tables"] = tables
        store.save()
        return key, old, value

    if key in SETTABLE_KEYS:
        old = config.get(key)
        store.data.setdefault("config", {})[key] = value
        store.save()
        return key, old, value

    raise ValueError(f"Unknown or read-only config key: {key!r}")


def describe_config(config: dict) -> str:
    """Human-readable rendering of the effective configuration."""
    lines = [
        f"currency_symbol: {config['currency_symbol']}",
        f"late_payout_days: {config['late_payout_days']}",
        f"fee_mismatch_threshold_cents: "
        f"{config['fee_mismatch_threshold_cents']}",
        f"short_payment_tolerance_cents: "
        f"{config['short_payment_tolerance_cents']}",
        f"match_window_days: {config['match_window_days']}",
        "",
        "Fee tables (pct% + fixed per order):",
    ]
    for name in sorted(config["fee_tables"]):
        table = config["fee_tables"][name]
        fixed = cents_to_dollars(int(table.get("fixed_cents", 0)))
        lines.append(
            f"  {name:<10} {table['pct']}% + "
            f"${fixed}  "
            f"-- {table.get('description', '')}")
    return "\n".join(lines)
