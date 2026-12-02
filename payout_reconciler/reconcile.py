"""Reconciliation engine.

Matches payouts to orders and flags every discrepancy:

* **unmatched_order** (critical) -- sold, never paid.
* **short_payment** (critical) -- paid less than the expected net.
* **duplicate_payout** (critical) -- the same money paid twice.
* **fee_mismatch** (warning) -- actual fees differ from the expected
  fee by more than the configured threshold (default $1.00).
* **late_payout** (warning) -- paid more than ``late_payout_days``
  (default 14) after the sale.
* **unmatched_payout** (warning) -- money arrived with no order behind it.
* **overpayment** (info) -- paid more than the expected net.

Matching is tried in order:

1. By ``payout_id`` -- the order's payout reference matches a payout.
2. Fallback: an unmatched payout whose amount equals the order's
   expected net and whose date falls within ``match_window_days`` of the
   sale (for exports that do not carry payout references).
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

from .fees import expected_fee_cents, expected_net_cents
from .models import (ORDER_AWAITING, ORDER_PAID, ORDER_PARTIAL,
                     ORDER_REFUNDED, PAYOUT_MATCHED, PAYOUT_PARTIAL,
                     PAYOUT_UNMATCHED)
from .money import days_between, format_money

SEVERITY_RANK = {"critical": 0, "warning": 1, "info": 2}


@dataclass
class Discrepancy:
    """One flagged problem, with the exact dollar amount involved."""

    kind: str
    severity: str
    marketplace: str
    ref: str                    # order id or payout id
    amount_cents: int           # size of the discrepancy
    message: str
    date: str = ""

    def to_dict(self) -> dict:
        return {
            "kind": self.kind,
            "severity": self.severity,
            "marketplace": self.marketplace,
            "ref": self.ref,
            "amount_cents": self.amount_cents,
            "amount": format_money(self.amount_cents),
            "message": self.message,
            "date": self.date,
        }


@dataclass
class OrderResult:
    order: object
    payout: object = None
    expected_net_cents: int = 0
    paid_cents: int = 0
    status: str = ORDER_AWAITING
    discrepancies: list = field(default_factory=list)


@dataclass
class PayoutResult:
    payout: object
    order_ids: list = field(default_factory=list)
    status: str = PAYOUT_UNMATCHED
    discrepancies: list = field(default_factory=list)


@dataclass
class Reconciliation:
    order_results: list
    payout_results: list
    discrepancies: list
    summary: dict

    def by_kind(self, kind: str) -> list:
        return [d for d in self.discrepancies if d.kind == kind]

    def count(self, kind: str) -> int:
        return len(self.by_kind(kind))


def reconcile(store, config: dict) -> Reconciliation:
    """Reconcile every order and payout in the store.

    The store's in-memory order/payout objects get their statuses updated;
    callers that want the update persisted should call ``store.save()``
    (or ``store.update_statuses(...)`` + save) afterwards.
    """
    orders = store.orders
    payouts = store.payouts
    fee_tables = config.get("fee_tables")
    late_days = int(config.get("late_payout_days", 14))
    fee_threshold = int(config.get("fee_mismatch_threshold_cents", 100))
    short_tolerance = int(config.get("short_payment_tolerance_cents", 50))
    match_window = int(config.get("match_window_days", 30))
    symbol = config.get("currency_symbol", "$")

    discrepancies: list = []
    order_results: list = []
    payout_by_key = {(p.marketplace.lower(), p.payout_id): p for p in payouts}
    payout_claimed_by = {}      # (marketplace, payout_id) -> [order ids]
    payout_results = {}

    def _payout_result(payout):
        key = (payout.marketplace.lower(), payout.payout_id)
        if key not in payout_results:
            payout_results[key] = PayoutResult(payout=payout)
        return payout_results[key]

    # -- pass 1: match by payout_id --------------------------------------
    for order in orders:
        expected_net = expected_net_cents(
            order.marketplace, order.gross_cents, order.shipping_cents,
            order.fba_cents, fee_tables)
        if expected_net is None:
            expected_net = (order.gross_cents - order.fees_cents
                            - order.shipping_cents)
        result = OrderResult(order=order,
                             expected_net_cents=expected_net,
                             paid_cents=order.paid_cents)
        order_results.append(result)

        if order.refunded_cents and order.refunded_cents >= order.gross_cents:
            order.status = ORDER_REFUNDED
            result.status = ORDER_REFUNDED
            continue

        payout = None
        if order.payout_id:
            payout = payout_by_key.get(
                (order.marketplace.lower(), order.payout_id))
        if payout is not None:
            result.payout = payout
            result.paid_cents = order.paid_cents
            order.matched_via = "payout_id"
            payout_claimed_by.setdefault(
                (order.marketplace.lower(), order.payout_id), []).append(
                    order.order_id)
            _payout_result(payout).order_ids.append(order.order_id)

    # -- pass 2: fallback amount + date-window matching ------------------
    unmatched_payouts = [
        p for p in payouts
        if (p.marketplace.lower(), p.payout_id) not in payout_claimed_by
    ]
    for result in order_results:
        order = result.order
        if result.payout is not None or result.status == ORDER_REFUNDED:
            continue
        if order.paid_cents:
            continue  # paid but the payout record is missing; handled below
        for payout in list(unmatched_payouts):
            if payout.marketplace.lower() != order.marketplace.lower():
                continue
            if payout.amount_cents != result.expected_net_cents:
                continue
            gap = days_between(order.order_date, payout.payout_date)
            if gap is None or gap < 0 or gap > match_window:
                continue
            result.payout = payout
            result.paid_cents = payout.amount_cents
            order.paid_cents = payout.amount_cents
            order.payout_id = payout.payout_id
            order.payout_date = payout.payout_date
            order.matched_via = "amount_date"
            payout_claimed_by.setdefault(
                (payout.marketplace.lower(), payout.payout_id), []).append(
                    order.order_id)
            _payout_result(payout).order_ids.append(order.order_id)
            unmatched_payouts.remove(payout)
            break

    # -- pass 3: per-order flags ------------------------------------------
    for result in order_results:
        order = result.order
        if result.status == ORDER_REFUNDED:
            continue
        expected_fee = expected_fee_cents(
            order.marketplace, order.gross_cents, order.fba_cents,
            fee_tables)
        if expected_fee is not None:
            fee_diff = order.fees_cents - expected_fee
            if abs(fee_diff) > fee_threshold:
                discrepancies.append(Discrepancy(
                    kind="fee_mismatch", severity="warning",
                    marketplace=order.marketplace, ref=order.order_id,
                    amount_cents=abs(fee_diff),
                    message=(f"Fees charged {format_money(order.fees_cents, symbol)} "
                             f"vs expected {format_money(expected_fee, symbol)} "
                             f"({format_money(abs(fee_diff), symbol)} "
                             f"{'over' if fee_diff > 0 else 'under'}charged)"),
                    date=order.order_date))
                result.discrepancies.append(discrepancies[-1])

        if result.payout is None:
            if order.paid_cents:
                # Money recorded on the order but no payout record exists.
                result.status = ORDER_PARTIAL
                order.status = ORDER_PARTIAL
                discrepancies.append(Discrepancy(
                    kind="unmatched_order", severity="critical",
                    marketplace=order.marketplace, ref=order.order_id,
                    amount_cents=order.paid_cents,
                    message=(f"Order has a payout reference "
                             f"{order.payout_id or '(none)'} but no matching "
                             f"payout record exists; "
                             f"{format_money(order.paid_cents, symbol)} "
                             f"unaccounted for"),
                    date=order.order_date))
            else:
                result.status = ORDER_AWAITING
                order.status = ORDER_AWAITING
                discrepancies.append(Discrepancy(
                    kind="unmatched_order", severity="critical",
                    marketplace=order.marketplace, ref=order.order_id,
                    amount_cents=result.expected_net_cents,
                    message=(f"Order sold {order.order_date} for "
                             f"{format_money(order.gross_cents, symbol)} "
                             f"but no payout received; expected net "
                             f"{format_money(result.expected_net_cents, symbol)} "
                             f"is missing"),
                    date=order.order_date))
            result.discrepancies.append(discrepancies[-1])
            continue

        # Matched: check amount, then timeliness.
        shortfall = result.expected_net_cents - result.paid_cents
        if shortfall > short_tolerance:
            result.status = ORDER_PARTIAL
            order.status = ORDER_PARTIAL
            discrepancies.append(Discrepancy(
                kind="short_payment", severity="critical",
                marketplace=order.marketplace, ref=order.order_id,
                amount_cents=shortfall,
                message=(f"Paid {format_money(result.paid_cents, symbol)} "
                         f"but expected net is "
                         f"{format_money(result.expected_net_cents, symbol)}; "
                         f"short by {format_money(shortfall, symbol)}"),
                date=order.order_date))
            result.discrepancies.append(discrepancies[-1])
        elif shortfall < -short_tolerance:
            result.status = ORDER_PAID
            order.status = ORDER_PAID
            discrepancies.append(Discrepancy(
                kind="overpayment", severity="info",
                marketplace=order.marketplace, ref=order.order_id,
                amount_cents=-shortfall,
                message=(f"Paid {format_money(result.paid_cents, symbol)} "
                         f"against expected net "
                         f"{format_money(result.expected_net_cents, symbol)}; "
                         f"overpaid by {format_money(-shortfall, symbol)}"),
                date=order.order_date))
            result.discrepancies.append(discrepancies[-1])
        else:
            result.status = ORDER_PAID
            order.status = ORDER_PAID

        payout_date = result.payout.payout_date or order.payout_date
        gap = days_between(order.order_date, payout_date)
        if gap is not None and gap > late_days:
            discrepancies.append(Discrepancy(
                kind="late_payout", severity="warning",
                marketplace=order.marketplace, ref=order.order_id,
                amount_cents=result.paid_cents,
                message=(f"Payout arrived {gap} days after the sale "
                         f"(limit {late_days} days) via "
                         f"{result.payout.payout_id}"),
                date=order.order_date))
            result.discrepancies.append(discrepancies[-1])

    # -- pass 4: per-payout flags -----------------------------------------
    # Duplicate payouts: same marketplace, same date, same amount, but a
    # different payout id -- the same money sent twice.
    by_date_amount = defaultdict(list)
    for payout in payouts:
        by_date_amount[(payout.marketplace.lower(), payout.payout_date,
                        payout.amount_cents)].append(payout)
    for group in by_date_amount.values():
        if len(group) < 2:
            continue
        group_sorted = sorted(group, key=lambda p: p.payout_id)
        for duplicate in group_sorted[1:]:
            discrepancies.append(Discrepancy(
                kind="duplicate_payout", severity="critical",
                marketplace=duplicate.marketplace, ref=duplicate.payout_id,
                amount_cents=duplicate.amount_cents,
                message=(f"Payout {duplicate.payout_id} for "
                         f"{format_money(duplicate.amount_cents, symbol)} on "
                         f"{duplicate.payout_date} duplicates "
                         f"{group_sorted[0].payout_id}; the same money "
                         f"appears to have been paid twice"),
                date=duplicate.payout_date))
            _payout_result(duplicate).discrepancies.append(
                discrepancies[-1])

    for payout in payouts:
        presult = _payout_result(payout)
        key = (payout.marketplace.lower(), payout.payout_id)
        claimed = payout_claimed_by.get(key, [])
        presult.order_ids = claimed
        payout.order_ids = claimed
        if not claimed:
            payout.status = PAYOUT_UNMATCHED
            presult.status = PAYOUT_UNMATCHED
            discrepancies.append(Discrepancy(
                kind="unmatched_payout", severity="warning",
                marketplace=payout.marketplace, ref=payout.payout_id,
                amount_cents=payout.amount_cents,
                message=(f"Payout of {format_money(payout.amount_cents, symbol)} "
                         f"on {payout.payout_date} has no matching order; "
                         f"money arrived with nothing to reconcile it against"),
                date=payout.payout_date))
            presult.discrepancies.append(discrepancies[-1])
            continue
        # Compare the payout total with the expected net of its orders.
        linked_expected = sum(
            r.expected_net_cents for r in order_results
            if r.order.order_id in claimed
            and r.order.marketplace.lower() == payout.marketplace.lower())
        if abs(payout.amount_cents - linked_expected) > short_tolerance:
            if payout.amount_cents < linked_expected:
                payout.status = PAYOUT_PARTIAL
                presult.status = PAYOUT_PARTIAL
            else:
                payout.status = PAYOUT_MATCHED
                presult.status = PAYOUT_MATCHED
        else:
            payout.status = PAYOUT_MATCHED
            presult.status = PAYOUT_MATCHED

    discrepancies.sort(key=lambda d: (SEVERITY_RANK[d.severity],
                                      -d.amount_cents))

    total_gross = sum(o.gross_cents for o in orders)
    total_fees = sum(o.fees_cents for o in orders)
    total_shipping = sum(o.shipping_cents for o in orders)
    total_refunds = sum(o.refunded_cents for o in orders)
    total_expected_net = sum(r.expected_net_cents for r in order_results)
    total_payouts = sum(p.amount_cents for p in payouts)
    summary = {
        "total_orders": len(orders),
        "total_payouts": len(payouts),
        "matched_orders": sum(1 for r in order_results
                              if r.status == ORDER_PAID),
        "partially_paid_orders": sum(
            1 for r in order_results if r.status == ORDER_PARTIAL),
        "awaiting_payout_orders": sum(
            1 for r in order_results if r.status == ORDER_AWAITING),
        "refunded_orders": sum(
            1 for r in order_results if r.status == ORDER_REFUNDED),
        "total_gross_cents": total_gross,
        "total_fees_cents": total_fees,
        "total_shipping_cents": total_shipping,
        "total_refunds_cents": total_refunds,
        "total_expected_net_cents": total_expected_net,
        "total_payouts_cents": total_payouts,
        "total_shortfall_cents": sum(
            d.amount_cents for d in discrepancies
            if d.kind == "short_payment"),
        "unmatched_orders": len([d for d in discrepancies
                                 if d.kind == "unmatched_order"]),
        "unmatched_payouts": len([d for d in discrepancies
                                  if d.kind == "unmatched_payout"]),
        "short_payments": len([d for d in discrepancies
                               if d.kind == "short_payment"]),
        "fee_mismatches": len([d for d in discrepancies
                               if d.kind == "fee_mismatch"]),
        "duplicate_payouts": len([d for d in discrepancies
                                  if d.kind == "duplicate_payout"]),
        "late_payouts": len([d for d in discrepancies
                            if d.kind == "late_payout"]),
        "overpayments": len([d for d in discrepancies
                             if d.kind == "overpayment"]),
        "total_discrepancies": len(discrepancies),
    }

    return Reconciliation(
        order_results=order_results,
        payout_results=list(payout_results.values()),
        discrepancies=discrepancies,
        summary=summary,
    )
