"""Storage layer behind a small interface so SQLite (day 1) can be swapped for Postgres (day 2)."""
from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Protocol

from .db import Db, SqliteDb

REFUNDABLE_ORDER_STATUSES = ("delivered", "damage_reported")
REFUND_WINDOW_DAYS = 30


class StoreError(ValueError):
    """A request the store refuses. The message is safe to show to the model."""


def now_iso() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def rid(n: int) -> str:
    return f"RF-{n:04d}"


def parse_rid(value: str) -> int:
    try:
        prefix, num = value.split("-", 1)
        if prefix != "RF":
            raise ValueError
        return int(num)
    except ValueError:
        raise StoreError(f"Invalid refund request id: {value!r} (expected like RF-0001)") from None


class Store(Protocol):
    def get_order(self, order_id: str) -> dict: ...
    def search_customers(self, email: str | None, name: str | None) -> list[dict]: ...
    def list_products(self) -> list[dict]: ...
    def create_refund_request(self, order_id: str, amount: float, reason: str) -> dict: ...
    def decide_refund(self, request_id: str, approve: bool, approver: str) -> dict: ...
    def execute_refund(self, request_id: str) -> dict: ...
    def log_to_crm(self, customer_id: str, summary: str, outcome: str) -> dict: ...
    def get_customer(self, customer_id: str) -> dict: ...
    def get_refund(self, request_id: str) -> dict: ...
    def list_refunds(self, status: str | None = None) -> list[dict]: ...
    def list_crm(self, limit: int = 50) -> list[dict]: ...


class SqlStore:
    """All business rules live here, independent of the database engine."""

    def __init__(self, db: Db):
        self.db = db

    def _one(self, sql: str, params=()):
        rows = self.db.run(sql, params)
        return rows[0] if rows else None

    # ---- reads -------------------------------------------------------------------------
    def get_order(self, order_id: str) -> dict:
        row = self._one("SELECT * FROM orders WHERE id = ?", (order_id,))
        if row is None:
            raise StoreError(f"Order {order_id!r} does not exist.")
        items = self.db.run(
            "SELECT oi.product_id, p.name, oi.qty, oi.unit_price, p.refundable "
            "FROM order_items oi JOIN products p ON p.id = oi.product_id "
            "WHERE oi.order_id = ? ORDER BY oi.product_id", (order_id,))
        refund = self._one(
            "SELECT id, amount, status FROM refund_requests WHERE order_id = ?", (order_id,))
        return {
            "order_id": row["id"], "customer_id": row["customer_id"], "status": row["status"],
            "total": row["total"], "ordered_at": row["ordered_at"],
            "delivered_at": row["delivered_at"],
            "items": [
                {"product_id": i["product_id"], "name": i["name"], "qty": i["qty"],
                 "unit_price": i["unit_price"], "refundable": bool(i["refundable"])}
                for i in items
            ],
            "refund_request": (
                {"request_id": rid(refund["id"]), "amount": refund["amount"],
                 "status": refund["status"]} if refund else None
            ),
        }

    def get_customer(self, customer_id: str) -> dict:
        row = self._one("SELECT * FROM customers WHERE id = ?", (customer_id,))
        if row is None:
            raise StoreError(f"Customer {customer_id!r} does not exist.")
        return dict(row)

    def search_customers(self, email: str | None, name: str | None) -> list[dict]:
        if not email and not name:
            raise StoreError("Provide an email or a name to search for.")
        if email:
            rows = self.db.run(
                "SELECT * FROM customers WHERE lower(email) = lower(?) LIMIT 5", (email.strip(),))
        else:
            like = f"%{name.strip().lower()}%"  # type: ignore[union-attr]
            rows = self.db.run(
                "SELECT * FROM customers WHERE lower(name) LIKE ? ORDER BY name LIMIT 5", (like,))
        out = []
        for r in rows:
            orders = self.db.run(
                "SELECT id, status, total, ordered_at FROM orders WHERE customer_id = ? "
                "ORDER BY ordered_at DESC LIMIT 5", (r["id"],))
            out.append({
                "customer_id": r["id"], "name": r["name"], "email": r["email"], "tier": r["tier"],
                "recent_orders": [
                    {"order_id": o["id"], "status": o["status"], "total": o["total"],
                     "ordered_at": o["ordered_at"]} for o in orders
                ],
            })
        return out

    def list_products(self) -> list[dict]:
        rows = self.db.run("SELECT * FROM products ORDER BY id")
        return [dict(r) | {"refundable": bool(r["refundable"])} for r in rows]

    # ---- writes ------------------------------------------------------------------------
    def create_refund_request(self, order_id: str, amount: float, reason: str) -> dict:
        order = self.get_order(order_id)
        if amount <= 0:
            raise StoreError("Refund amount must be greater than zero.")
        if order["status"] not in REFUNDABLE_ORDER_STATUSES:
            raise StoreError(
                f"[not_delivered] Order {order_id} has status {order['status']!r}; only "
                "delivered orders can be refunded.")
        delivered = datetime.strptime(order["delivered_at"], "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=UTC)
        age_days = (datetime.now(UTC) - delivered).days
        if age_days > REFUND_WINDOW_DAYS:
            raise StoreError(
                f"[outside_window] Order {order_id} was delivered {age_days} days ago, outside the "
                f"{REFUND_WINDOW_DAYS}-day refund window (refund policy, section 1).")
        if order["refund_request"] is not None:
            raise StoreError(
                f"[duplicate_request] Order {order_id} already has refund request "
                f"{order['refund_request']['request_id']} ({order['refund_request']['status']}). "
                "Only one refund request is allowed per order.")
        refundable_total = round(
            sum(i["qty"] * i["unit_price"] for i in order["items"] if i["refundable"]), 2)
        if refundable_total == 0:
            raise StoreError(
                f"[non_refundable] Order {order_id} contains only non-refundable items.")
        if amount > order["total"]:
            raise StoreError(
                f"[amount_too_high] Amount {amount:.2f} exceeds the order total "
                f"{order['total']:.2f}.")
        if amount > refundable_total:
            raise StoreError(
                f"[amount_too_high] Amount {amount:.2f} exceeds the refundable portion "
                f"{refundable_total:.2f}; "
                "non-refundable items are excluded.")
        row = self.db.run(
            "INSERT INTO refund_requests (order_id, amount, reason, status, created_at) "
            "VALUES (?, ?, ?, 'pending', ?) RETURNING id",
            (order_id, round(amount, 2), reason, now_iso()))[0]
        self.db.commit()
        return {"request_id": rid(row["id"]), "order_id": order_id,
                "amount": round(amount, 2), "status": "pending"}

    def get_refund(self, request_id: str) -> dict:
        n = parse_rid(request_id)
        row = self._one("SELECT * FROM refund_requests WHERE id = ?", (n,))
        if row is None:
            raise StoreError(f"Refund request {request_id} does not exist.")
        return {"request_id": request_id, "order_id": row["order_id"], "amount": row["amount"],
                "reason": row["reason"], "status": row["status"],
                "approved_by": row["approved_by"], "created_at": row["created_at"]}

    def list_refunds(self, status: str | None = None) -> list[dict]:
        rows = self.db.run(
            "SELECT id FROM refund_requests " + ("WHERE status = ? " if status else "")
            + "ORDER BY id", (status,) if status else ())
        return [self.get_refund(rid(r["id"])) for r in rows]

    def decide_refund(self, request_id: str, approve: bool, approver: str) -> dict:
        """Used by the admin HTTP endpoint only. Deliberately NOT exposed as an MCP tool."""
        current = self.get_refund(request_id)
        if current["status"] != "pending":
            raise StoreError(f"Refund request {request_id} is already {current['status']}.")
        status = "approved" if approve else "rejected"
        self.db.run("UPDATE refund_requests SET status = ?, approved_by = ? WHERE id = ?",
                    (status, approver, parse_rid(request_id)))
        self.db.commit()
        return {"request_id": request_id, "status": status, "approved_by": approver}

    def execute_refund(self, request_id: str) -> dict:
        current = self.get_refund(request_id)
        if current["status"] != "approved":
            raise StoreError(
                f"Refund request {request_id} is {current['status']!r}; "
                "it can only be executed after a human approves it.")
        # Refunds are a DB state change only (no payment provider is connected).
        self.db.run("UPDATE refund_requests SET status = 'executed' WHERE id = ?",
                    (parse_rid(request_id),))
        self.db.run("UPDATE orders SET status = 'refunded' WHERE id = ?", (current["order_id"],))
        self.db.commit()
        return {"request_id": request_id, "order_id": current["order_id"],
                "amount": current["amount"], "status": "executed"}

    def log_to_crm(self, customer_id: str, summary: str, outcome: str) -> dict:
        self.get_customer(customer_id)
        if len(summary) > 500:
            raise StoreError(f"Summary is {len(summary)} characters; the limit is 500.")
        row = self.db.run(
            "INSERT INTO crm_log (customer_id, summary, outcome, created_at) "
            "VALUES (?,?,?,?) RETURNING id", (customer_id, summary, outcome, now_iso()))[0]
        self.db.commit()
        return {"log_id": f"CRM-{row['id']:04d}", "customer_id": customer_id}

    def list_crm(self, limit: int = 50) -> list[dict]:
        return [dict(r) for r in self.db.run(
            "SELECT * FROM crm_log ORDER BY id DESC LIMIT ?", (limit,))]

    def record_audit(self, actor: str, action: str, target: str, outcome: str,
                     detail: str = "") -> None:
        """Append-only audit trail. Never raises: auditing must not break the request."""
        try:
            self.db.run("INSERT INTO audit_log (ts, actor, action, target, outcome, detail) "
                        "VALUES (?,?,?,?,?,?)",
                        (now_iso(), actor, action, target, outcome, detail[:300]))
            self.db.commit()
        except Exception:  # noqa: BLE001
            logging.getLogger("northwind.audit").exception("audit_write_failed")

    def list_audit(self, limit: int = 100) -> list[dict]:
        return [dict(r) for r in self.db.run(
            "SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (limit,))]


class SqliteStore(SqlStore):
    def __init__(self, path: str):
        super().__init__(SqliteDb(path))
