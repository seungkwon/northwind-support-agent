"""Storage layer behind a small interface so SQLite (day 1) can be swapped for Postgres (day 2)."""
from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from typing import Protocol

SCHEMA = """
CREATE TABLE IF NOT EXISTS customers (
  id TEXT PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL UNIQUE,
  tier TEXT NOT NULL CHECK (tier IN ('standard','vip')), created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS products (
  id TEXT PRIMARY KEY, name TEXT NOT NULL, price REAL NOT NULL,
  category TEXT NOT NULL, refundable INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS orders (
  id TEXT PRIMARY KEY, customer_id TEXT NOT NULL REFERENCES customers(id),
  status TEXT NOT NULL, total REAL NOT NULL, ordered_at TEXT NOT NULL, delivered_at TEXT);
CREATE TABLE IF NOT EXISTS order_items (
  order_id TEXT NOT NULL REFERENCES orders(id), product_id TEXT NOT NULL REFERENCES products(id),
  qty INTEGER NOT NULL, unit_price REAL NOT NULL);
CREATE TABLE IF NOT EXISTS refund_requests (
  id INTEGER PRIMARY KEY AUTOINCREMENT, order_id TEXT NOT NULL REFERENCES orders(id),
  amount REAL NOT NULL, reason TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('pending','approved','rejected','executed')),
  approved_by TEXT, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS crm_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT, customer_id TEXT NOT NULL REFERENCES customers(id),
  summary TEXT NOT NULL, outcome TEXT NOT NULL, created_at TEXT NOT NULL);
"""

REFUNDABLE_ORDER_STATUSES = ("delivered", "damage_reported")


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


class SqliteStore:
    def __init__(self, path: str):
        self.path = path
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.executescript(SCHEMA)

    # ---- reads -------------------------------------------------------------------------
    def get_order(self, order_id: str) -> dict:
        row = self.conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
        if row is None:
            raise StoreError(f"Order {order_id!r} does not exist.")
        items = self.conn.execute(
            "SELECT oi.product_id, p.name, oi.qty, oi.unit_price, p.refundable "
            "FROM order_items oi JOIN products p ON p.id = oi.product_id WHERE oi.order_id = ?",
            (order_id,),
        ).fetchall()
        refund = self.conn.execute(
            "SELECT id, amount, status FROM refund_requests WHERE order_id = ?", (order_id,)
        ).fetchone()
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
        row = self.conn.execute("SELECT * FROM customers WHERE id = ?", (customer_id,)).fetchone()
        if row is None:
            raise StoreError(f"Customer {customer_id!r} does not exist.")
        return dict(row)

    def search_customers(self, email: str | None, name: str | None) -> list[dict]:
        if not email and not name:
            raise StoreError("Provide an email or a name to search for.")
        if email:
            rows = self.conn.execute(
                "SELECT * FROM customers WHERE lower(email) = lower(?) LIMIT 5", (email.strip(),)
            ).fetchall()
        else:
            like = f"%{name.strip().lower()}%"  # type: ignore[union-attr]
            rows = self.conn.execute(
                "SELECT * FROM customers WHERE lower(name) LIKE ? ORDER BY name LIMIT 5", (like,)
            ).fetchall()
        out = []
        for r in rows:
            orders = self.conn.execute(
                "SELECT id, status, total, ordered_at FROM orders WHERE customer_id = ? "
                "ORDER BY ordered_at DESC LIMIT 5", (r["id"],),
            ).fetchall()
            out.append({
                "customer_id": r["id"], "name": r["name"], "email": r["email"], "tier": r["tier"],
                "recent_orders": [
                    {"order_id": o["id"], "status": o["status"], "total": o["total"],
                     "ordered_at": o["ordered_at"]} for o in orders
                ],
            })
        return out

    def list_products(self) -> list[dict]:
        rows = self.conn.execute("SELECT * FROM products ORDER BY id").fetchall()
        return [dict(r) | {"refundable": bool(r["refundable"])} for r in rows]

    # ---- writes ------------------------------------------------------------------------
    def create_refund_request(self, order_id: str, amount: float, reason: str) -> dict:
        order = self.get_order(order_id)
        if amount <= 0:
            raise StoreError("Refund amount must be greater than zero.")
        if order["status"] not in REFUNDABLE_ORDER_STATUSES:
            raise StoreError(
                f"Order {order_id} has status {order['status']!r}; only delivered orders "
                "can be refunded.")
        if order["refund_request"] is not None:
            raise StoreError(
                f"Order {order_id} already has refund request "
                f"{order['refund_request']['request_id']} ({order['refund_request']['status']}). "
                "Only one refund request is allowed per order.")
        refundable_total = round(
            sum(i["qty"] * i["unit_price"] for i in order["items"] if i["refundable"]), 2)
        if refundable_total == 0:
            raise StoreError(f"Order {order_id} contains only non-refundable items.")
        if amount > order["total"]:
            raise StoreError(
                f"Amount {amount:.2f} exceeds the order total {order['total']:.2f}.")
        if amount > refundable_total:
            raise StoreError(
                f"Amount {amount:.2f} exceeds the refundable portion {refundable_total:.2f}; "
                "non-refundable items are excluded.")
        cur = self.conn.execute(
            "INSERT INTO refund_requests (order_id, amount, reason, status, created_at) "
            "VALUES (?, ?, ?, 'pending', ?)", (order_id, round(amount, 2), reason, now_iso()))
        self.conn.commit()
        return {"request_id": rid(cur.lastrowid), "order_id": order_id,
                "amount": round(amount, 2), "status": "pending"}

    def decide_refund(self, request_id: str, approve: bool, approver: str) -> dict:
        """Used by the admin HTTP endpoint only. Deliberately NOT exposed as an MCP tool."""
        n = parse_rid(request_id)
        row = self.conn.execute("SELECT * FROM refund_requests WHERE id = ?", (n,)).fetchone()
        if row is None:
            raise StoreError(f"Refund request {request_id} does not exist.")
        if row["status"] != "pending":
            raise StoreError(f"Refund request {request_id} is already {row['status']}.")
        status = "approved" if approve else "rejected"
        self.conn.execute(
            "UPDATE refund_requests SET status = ?, approved_by = ? WHERE id = ?",
            (status, approver, n))
        self.conn.commit()
        return {"request_id": request_id, "status": status, "approved_by": approver}

    def execute_refund(self, request_id: str) -> dict:
        n = parse_rid(request_id)
        row = self.conn.execute("SELECT * FROM refund_requests WHERE id = ?", (n,)).fetchone()
        if row is None:
            raise StoreError(f"Refund request {request_id} does not exist.")
        if row["status"] != "approved":
            raise StoreError(
                f"Refund request {request_id} is {row['status']!r}; "
                "it can only be executed after a human approves it.")
        # Refunds are a DB state change only (no payment provider is connected).
        self.conn.execute("UPDATE refund_requests SET status = 'executed' WHERE id = ?", (n,))
        self.conn.execute("UPDATE orders SET status = 'refunded' WHERE id = ?", (row["order_id"],))
        self.conn.commit()
        return {"request_id": request_id, "order_id": row["order_id"],
                "amount": row["amount"], "status": "executed"}

    def log_to_crm(self, customer_id: str, summary: str, outcome: str) -> dict:
        self.get_customer(customer_id)
        if len(summary) > 500:
            raise StoreError(f"Summary is {len(summary)} characters; the limit is 500.")
        cur = self.conn.execute(
            "INSERT INTO crm_log (customer_id, summary, outcome, created_at) VALUES (?,?,?,?)",
            (customer_id, summary, outcome, now_iso()))
        self.conn.commit()
        return {"log_id": f"CRM-{cur.lastrowid:04d}", "customer_id": customer_id}
