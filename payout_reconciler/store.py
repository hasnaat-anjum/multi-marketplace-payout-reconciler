"""Persistent store: one atomic JSON file with a .bak backup.

The store holds every order, every payout, the import history and the
user's config overrides.  Writes are atomic -- the new content is written
to a temporary file in the same directory and then moved into place with
``os.replace`` -- so a crash mid-save can never leave a half-written file.
Before each replace, the previous good copy is kept as ``<file>.bak``.

Re-importing the same file never double-counts: orders dedup on
``(marketplace, order_id)`` and payouts dedup on
``(marketplace, payout_id, amount, date)``.
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from .models import Order, Payout

DEFAULT_STORE_PATH = Path.home() / ".payout_reconciler" / "store.json"


class Store:
    """A JSON-backed store of orders, payouts, imports and config."""

    def __init__(self, path=None):
        self.path = Path(path) if path else DEFAULT_STORE_PATH
        self.data = self._empty()
        self.load()

    @staticmethod
    def _empty() -> dict:
        return {"orders": [], "payouts": [], "imports": [], "config": {}}

    # -- loading / saving -------------------------------------------------

    def load(self) -> None:
        """Load the store file; fall back to the .bak copy if it is corrupt."""
        if not self.path.exists():
            self.data = self._empty()
            return
        try:
            with open(self.path, "r", encoding="utf-8") as fh:
                self.data = json.load(fh)
        except (json.JSONDecodeError, OSError):
            backup = self.path.with_suffix(self.path.suffix + ".bak")
            if backup.exists():
                with open(backup, "r", encoding="utf-8") as fh:
                    self.data = json.load(fh)
            else:
                self.data = self._empty()
        self.data.setdefault("orders", [])
        self.data.setdefault("payouts", [])
        self.data.setdefault("imports", [])
        self.data.setdefault("config", {})

    def save(self) -> None:
        """Atomically write the store, keeping the previous copy as .bak."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(self.data, indent=2, sort_keys=True)
        fd, tmp_name = tempfile.mkstemp(
            dir=str(self.path.parent), prefix=self.path.name + ".", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(payload)
                fh.flush()
                os.fsync(fh.fileno())
            if self.path.exists():
                shutil.copy2(self.path,
                             self.path.with_suffix(self.path.suffix + ".bak"))
            os.replace(tmp_name, self.path)
        except BaseException:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise

    # -- accessors --------------------------------------------------------

    @property
    def orders(self) -> list:
        return [Order.from_dict(d) for d in self.data.get("orders", [])]

    @property
    def payouts(self) -> list:
        return [Payout.from_dict(d) for d in self.data.get("payouts", [])]

    def replace_all(self, orders: list, payouts: list) -> None:
        """Replace the whole dataset (used by the demo loader)."""
        self.data["orders"] = [o.to_dict() for o in orders]
        self.data["payouts"] = [p.to_dict() for p in payouts]

    # -- imports with dedup ----------------------------------------------

    def add_import(self, orders: list, payouts: list, source_file: str,
                   errors: list | None = None) -> dict:
        """Add imported rows, skipping anything already in the store.

        Returns a summary dict with added/skipped counts.  The import is
        recorded in the history log either way.
        """
        existing_orders = {o.key() for o in self.orders}
        existing_payouts = {p.key() for p in self.payouts}

        added_orders = skipped_orders = 0
        for order in orders:
            if order.key() in existing_orders:
                skipped_orders += 1
                continue
            self.data["orders"].append(order.to_dict())
            existing_orders.add(order.key())
            added_orders += 1

        added_payouts = skipped_payouts = 0
        for payout in payouts:
            if payout.key() in existing_payouts:
                skipped_payouts += 1
                continue
            self.data["payouts"].append(payout.to_dict())
            existing_payouts.add(payout.key())
            added_payouts += 1

        self.record_import(source_file, added_orders, skipped_orders,
                           added_payouts, skipped_payouts, errors or [])
        return {
            "added_orders": added_orders,
            "skipped_orders": skipped_orders,
            "added_payouts": added_payouts,
            "skipped_payouts": skipped_payouts,
        }

    def record_import(self, source_file: str, added_orders: int,
                      skipped_orders: int, added_payouts: int,
                      skipped_payouts: int, errors: list) -> None:
        """Append one entry to the import history log."""
        self.data.setdefault("imports", []).append({
            "date": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "file": str(source_file),
            "added_orders": added_orders,
            "skipped_orders": skipped_orders,
            "added_payouts": added_payouts,
            "skipped_payouts": skipped_payouts,
            "errors": list(errors),
        })

    # -- status updates ---------------------------------------------------

    def update_statuses(self, orders: list, payouts: list) -> None:
        """Write back order/payout statuses after a reconciliation run."""
        order_map = {o.key(): o for o in orders}
        for row in self.data.get("orders", []):
            match = order_map.get(
                (str(row.get("marketplace", "")).lower(),
                 str(row.get("order_id", "")).strip()))
            if match is not None:
                row["status"] = match.status
                row["matched_via"] = match.matched_via
        payout_map = {(str(p.marketplace).lower(), p.payout_id): p
                      for p in payouts}
        for row in self.data.get("payouts", []):
            match = payout_map.get(
                (str(row.get("marketplace", "")).lower(),
                 str(row.get("payout_id", ""))))
            if match is not None:
                row["status"] = match.status
                row["order_ids"] = list(match.order_ids)
