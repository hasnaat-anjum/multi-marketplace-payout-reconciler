"""CSV importers for marketplace payout reports.

Every marketplace exports a different CSV layout, so each importer maps
its own column names onto one canonical set of fields.  Headers are
matched by *alias*: any recognised spelling of a column works, so a
renamed or reordered export still imports.  The marketplace can also be
auto-detected from distinctive headers (``settlement-id`` means Amazon,
``listing fee`` means Etsy, ...).

Importing is error-tolerant by design: a bad row (missing ids, an
unparseable amount) is skipped and reported in the import result, never
allowed to crash the whole import.  A summary of skipped rows is printed
so the seller can fix the source file.

Canonical fields
-----------------
order_id, order_date, title, gross, fee, transaction_fee, processing_fee,
listing_fee, referral_fee, fba_fee, shipping, tax, refund,
payout_id, payout_date, payout_amount.
"""

from __future__ import annotations

import csv
import re
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from .fees import expected_net_cents, normalise_marketplace
from .models import ORDER_AWAITING, ORDER_PAID, ORDER_REFUNDED, Order, Payout
from .money import parse_date, to_cents

# Canonical field -> recognised header spellings.  Headers are normalised
# (lower-cased, punctuation/whitespace stripped) before matching.
FIELD_ALIASES = {
    "order_id": ["orderid", "ordernumber", "order", "transactionid",
                 "transactionnumber"],
    "order_date": ["orderdate", "saledate", "date", "purchasedate",
                   "transactiondate", "orderdatetime"],
    "title": ["itemtitle", "title", "item", "listingtitle", "product",
              "sku", "itemname"],
    "gross": ["grossamount", "gross", "saleprice", "itemprice", "total",
              "amount", "grosssales", "ordertotal", "price"],
    "fee": ["finalvaluefee", "sellingfee", "fee", "fees", "totalfees",
            "marketplacefee"],
    "transaction_fee": ["transactionfee"],
    "processing_fee": ["paymentprocessingfee", "processingfee",
                       "paymentfee"],
    "listing_fee": ["listingfee"],
    "referral_fee": ["referralfee"],
    "fba_fee": ["fbafee", "fulfilmentfee", "fulfillmentfee"],
    "shipping": ["shippingcost", "shipping", "shippingprice", "postage",
                 "deliveryfee"],
    "tax": ["taxcollected", "tax", "salestax"],
    "refund": ["refundamount", "refunded", "refund"],
    "payout_id": ["payoutid", "payoutreference", "settlementid",
                  "settlementreference", "paymentid", "depositid"],
    "payout_date": ["payoutdate", "settlementdate", "paymentdate",
                    "depositdate"],
    "payout_amount": ["payoutamount", "settlementamount", "amountpaid",
                      "netpayout", "depositamount"],
}

# Distinctive headers that identify a marketplace when --marketplace is
# not given.  Checked in order; the first match wins.
MARKETPLACE_SIGNATURES = [
    ("amazon", {"settlementid", "referralfee"}),
    ("etsy", {"listingfee", "transactionfee"}),
    ("ebay", {"finalvaluefee"}),
    ("facebook", {"sellingfee"}),
]


def _normalise_header(header: str) -> str:
    """Lower-case and strip all non-alphanumeric characters."""
    return re.sub(r"[^a-z0-9]", "", str(header).strip().lower())


# Normalised alias -> canonical field, built once at import time.
_ALIAS_TO_FIELD = {}
for _field, _aliases in FIELD_ALIASES.items():
    for _alias in _aliases:
        _ALIAS_TO_FIELD[_alias] = _field


@dataclass
class ImportResult:
    """Outcome of importing one CSV file."""

    marketplace: str = ""
    source: str = ""
    orders: list = field(default_factory=list)
    payouts: list = field(default_factory=list)
    imported_rows: int = 0
    skipped_rows: int = 0
    errors: list = field(default_factory=list)

    @property
    def total_rows(self) -> int:
        return self.imported_rows + self.skipped_rows


def detect_marketplace(headers) -> str | None:
    """Guess the marketplace from the file's headers; ``None`` if unclear."""
    normalised = {_normalise_header(h) for h in headers}
    for marketplace, signature in MARKETPLACE_SIGNATURES:
        if normalised & signature:
            return marketplace
    return None


def _header_map(headers) -> dict:
    """Map canonical field -> the file's actual header text for that field."""
    mapping = {}
    for header in headers:
        if header is None:
            continue
        field = _ALIAS_TO_FIELD.get(_normalise_header(header))
        if field and field not in mapping:
            mapping[field] = header
    return mapping


def _cell(row: dict, header_map: dict, field_name: str) -> str:
    header = header_map.get(field_name)
    if header is None:
        return ""
    value = row.get(header)
    return "" if value is None else str(value).strip()


def _money_cell(row: dict, header_map: dict, field_name: str,
                line_no: int, errors: list) -> int:
    """Parse a money cell; bad values become an error and return None."""
    raw = _cell(row, header_map, field_name)
    if raw == "":
        return 0
    try:
        return to_cents(raw)
    except ValueError:
        errors.append(f"line {line_no}: cannot parse {field_name} "
                      f"amount {raw!r}; row skipped")
        return None


def import_csv(path, marketplace: str | None = None,
               fee_tables: dict | None = None) -> ImportResult:
    """Import one marketplace payout CSV.

    ``marketplace`` forces the marketplace; otherwise it is auto-detected
    from the headers.  Returns an :class:`ImportResult` with the parsed
    orders and aggregated payouts plus any per-row errors.
    """
    path = Path(path)
    result = ImportResult(source=str(path))
    if not path.exists():
        result.errors.append(f"file not found: {path}")
        return result

    with open(path, "r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        if reader.fieldnames is None:
            result.errors.append("file has no header row")
            return result
        header_map = _header_map(reader.fieldnames)
        detected = marketplace or detect_marketplace(reader.fieldnames)
        result.marketplace = normalise_marketplace(detected or "")
        if not result.marketplace:
            result.errors.append(
                "could not detect marketplace from headers; pass "
                "--marketplace explicitly")
            return result
        result.marketplace = result.marketplace

        # Aggregate payout rows by payout id: several orders share one payout.
        payout_groups = {}
        payout_order = []

        for line_no, row in enumerate(reader, start=2):
            order_id = _cell(row, header_map, "order_id")
            payout_id = _cell(row, header_map, "payout_id")
            if not order_id and not payout_id:
                result.skipped_rows += 1
                result.errors.append(
                    f"line {line_no}: no order id and no payout id; "
                    "row skipped")
                continue

            gross = _money_cell(row, header_map, "gross", line_no,
                                result.errors)
            if gross is None:
                result.skipped_rows += 1
                continue
            fee = _money_cell(row, header_map, "fee", line_no, result.errors)
            txn = _money_cell(row, header_map, "transaction_fee", line_no,
                              result.errors)
            proc = _money_cell(row, header_map, "processing_fee", line_no,
                               result.errors)
            listing = _money_cell(row, header_map, "listing_fee", line_no,
                                  result.errors)
            referral = _money_cell(row, header_map, "referral_fee", line_no,
                                   result.errors)
            fba = _money_cell(row, header_map, "fba_fee", line_no,
                              result.errors)
            shipping = _money_cell(row, header_map, "shipping", line_no,
                                   result.errors)
            tax = _money_cell(row, header_map, "tax", line_no, result.errors)
            refund = _money_cell(row, header_map, "refund", line_no,
                                 result.errors)
            payout_amount = _money_cell(row, header_map, "payout_amount",
                                        line_no, result.errors)
            if None in (fee, txn, proc, listing, referral, fba, shipping,
                        tax, refund, payout_amount):
                result.skipped_rows += 1
                continue

            order_date_raw = _cell(row, header_map, "order_date")
            order_date = parse_date(order_date_raw)
            order_date_iso = order_date.isoformat() if order_date else ""
            payout_date_raw = _cell(row, header_map, "payout_date")
            payout_date = parse_date(payout_date_raw)
            payout_date_iso = payout_date.isoformat() if payout_date else ""

            # Total actual fees: the single fee column, or the sum of the
            # split fee columns (Etsy: transaction + processing + listing;
            # Amazon: referral + FBA).
            total_fees = (fee + txn + proc + listing + referral + fba)

            if order_id:
                expected_net = expected_net_cents(
                    result.marketplace, gross, shipping, fba, fee_tables)
                if expected_net is None:
                    # Unknown marketplace: fall back to actuals.
                    expected_net = gross - total_fees - shipping
                status = ORDER_AWAITING
                if refund and refund >= gross:
                    status = ORDER_REFUNDED
                elif payout_id and payout_amount:
                    status = ORDER_PAID
                order = Order(
                    order_id=order_id,
                    marketplace=result.marketplace,
                    order_date=order_date_iso,
                    title=_cell(row, header_map, "title"),
                    gross_cents=gross,
                    fees_cents=total_fees,
                    shipping_cents=shipping,
                    tax_cents=tax,
                    fba_cents=fba,
                    refunded_cents=refund,
                    payout_id=payout_id,
                    payout_date=payout_date_iso,
                    paid_cents=payout_amount if payout_id else 0,
                    expected_net_cents=expected_net,
                    status=status,
                )
                result.orders.append(order)
                result.imported_rows += 1
            else:
                # Payout-only row: money arrived with no order attached.
                result.imported_rows += 1

            if payout_id and payout_amount:
                group = payout_groups.get(payout_id)
                if group is None:
                    group = {
                        "payout_id": payout_id,
                        "marketplace": result.marketplace,
                        "payout_date": payout_date_iso,
                        "amount_cents": 0,
                        "period_start": order_date_iso,
                        "period_end": order_date_iso,
                        "order_ids": [],
                    }
                    payout_groups[payout_id] = group
                    payout_order.append(payout_id)
                group["amount_cents"] += payout_amount
                if order_date_iso:
                    if not group["period_start"] or \
                            order_date_iso < group["period_start"]:
                        group["period_start"] = order_date_iso
                    if not group["period_end"] or \
                            order_date_iso > group["period_end"]:
                        group["period_end"] = order_date_iso
                if order_id and order_id not in group["order_ids"]:
                    group["order_ids"].append(order_id)

        for payout_id in payout_order:
            group = payout_groups[payout_id]
            result.payouts.append(Payout(
                payout_id=group["payout_id"],
                marketplace=group["marketplace"],
                payout_date=group["payout_date"],
                amount_cents=group["amount_cents"],
                period_start=group["period_start"],
                period_end=group["period_end"],
                order_ids=group["order_ids"],
            ))

    return result


# Convenience wrappers: each marketplace's importer is the generic one
# with the marketplace forced, so exports keep working even if their
# headers lose the distinctive columns.
def import_ebay(path, fee_tables=None) -> ImportResult:
    return import_csv(path, marketplace="ebay", fee_tables=fee_tables)


def import_etsy(path, fee_tables=None) -> ImportResult:
    return import_csv(path, marketplace="etsy", fee_tables=fee_tables)


def import_amazon(path, fee_tables=None) -> ImportResult:
    return import_csv(path, marketplace="amazon", fee_tables=fee_tables)


def import_facebook(path, fee_tables=None) -> ImportResult:
    return import_csv(path, marketplace="facebook", fee_tables=fee_tables)


def import_generic(path, marketplace, fee_tables=None) -> ImportResult:
    """Import a CSV for any marketplace, forcing ``marketplace``."""
    return import_csv(path, marketplace=marketplace, fee_tables=fee_tables)
