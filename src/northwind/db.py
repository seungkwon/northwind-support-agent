"""Tiny DB adapters so one store implementation runs on SQLite (tests, quick start) and
Postgres (docker compose, deployment). SQL is written once with `?` placeholders."""
from __future__ import annotations

import sqlite3
from collections.abc import Mapping, Sequence
from typing import Any, Protocol

SQLITE_SCHEMA = """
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
CREATE TABLE IF NOT EXISTS audit_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, actor TEXT NOT NULL,
  action TEXT NOT NULL, target TEXT NOT NULL, outcome TEXT NOT NULL, detail TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS api_threads (
  thread_id TEXT PRIMARY KEY, customer_id TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS api_pending (
  request_id TEXT PRIMARY KEY, thread_id TEXT NOT NULL, customer_id TEXT NOT NULL);
"""

POSTGRES_SCHEMA = (SQLITE_SCHEMA
                   .replace("REAL", "DOUBLE PRECISION")
                   .replace("INTEGER PRIMARY KEY AUTOINCREMENT", "SERIAL PRIMARY KEY"))

TABLES = ("audit_log", "api_pending", "api_threads", "crm_log", "refund_requests", "order_items", "orders", "products", "customers")


class Db(Protocol):
    dialect: str

    def run(self, sql: str, params: Sequence[Any] = ()) -> list[Mapping[str, Any]]: ...
    def commit(self) -> None: ...
    def reset_schema(self) -> None: ...
    def close(self) -> None: ...


class SqliteDb:
    dialect = "sqlite"

    def __init__(self, path: str):
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.executescript(SQLITE_SCHEMA)

    def run(self, sql, params=()):
        cur = self.conn.execute(sql, tuple(params))
        return [dict(r) for r in cur.fetchall()] if cur.description else []

    def commit(self):
        self.conn.commit()

    def reset_schema(self):
        for t in TABLES:
            self.conn.execute(f"DELETE FROM {t}")
        self.conn.commit()

    def close(self):
        self.conn.close()


class PostgresDb:
    dialect = "postgres"

    def __init__(self, url: str):
        import psycopg
        from psycopg.rows import dict_row

        self.conn = psycopg.connect(url, row_factory=dict_row)
        self._writing = False
        self.conn.execute(POSTGRES_SCHEMA)
        self.conn.commit()

    def run(self, sql, params=()):
        cur = self.conn.execute(sql.replace("?", "%s"), tuple(params))
        rows = list(cur.fetchall()) if cur.description else []
        if sql.lstrip().upper().startswith("SELECT"):
            # Do not sit "idle in transaction" after a read: that holds locks and blocks
            # TRUNCATE/DDL elsewhere. Writes stay in one transaction until commit().
            if not self._writing:
                self.conn.commit()
        else:
            self._writing = True
        return rows

    def commit(self):
        self.conn.commit()
        self._writing = False

    def close(self):
        self.conn.close()

    def reset_schema(self):
        self.conn.execute(f"TRUNCATE {', '.join(TABLES)} RESTART IDENTITY CASCADE")
        self.conn.commit()


def connect(target: str) -> Db:
    """`postgresql://...` -> Postgres, anything else is treated as a SQLite file path."""
    if target.startswith(("postgresql://", "postgres://")):
        return PostgresDb(target)
    return SqliteDb(target)
