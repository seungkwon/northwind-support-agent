"""Deterministic synthetic data for the fictional shop 'Northwind Goods'.

Specific orders are planted so each demo scenario has data to work with:
  NW-1001  damage reported, delivered 5 days ago        (scenario 1: refund after human approval)
  NW-1002  delivered 45 days ago                        (scenario 2: outside the 30-day window)
  NW-1003  still in transit
  NW-1004  mixes refundable and non-refundable items    (server-side refund cap)
  C001     VIP customer
  C002     three refunded orders in the last 30 days    (frequent-refund customer)
"""
from __future__ import annotations

import os
import random
from datetime import UTC, datetime, timedelta


NOW = datetime.now(UTC).replace(microsecond=0)


def iso(days_ago: float) -> str:
    return (NOW - timedelta(days=days_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")


CUSTOMERS = [
    ("C001", "Maya Collins", "maya.collins@example.test", "vip"),
    ("C002", "Jonas Berg", "jonas.berg@example.test", "standard"),
    ("C003", "Priya Nair", "priya.nair@example.test", "standard"),
    ("C004", "Tomas Ortega", "tomas.ortega@example.test", "standard"),
    ("C005", "Hannah Weiss", "hannah.weiss@example.test", "standard"),
    ("C006", "Liam O'Connor", "liam.oconnor@example.test", "standard"),
    ("C007", "Aiko Tanaka", "aiko.tanaka@example.test", "standard"),
    ("C008", "Samuel Adeyemi", "samuel.adeyemi@example.test", "standard"),
    ("C009", "Elena Petrova", "elena.petrova@example.test", "standard"),
    ("C010", "Noah Fischer", "noah.fischer@example.test", "standard"),
    ("C011", "Sofia Marino", "sofia.marino@example.test", "standard"),
    ("C012", "Ethan Brooks", "ethan.brooks@example.test", "standard"),
    ("C013", "Amara Okafor", "amara.okafor@example.test", "standard"),
    ("C014", "Lucas Moreau", "lucas.moreau@example.test", "standard"),
    ("C015", "Chloe Bennett", "chloe.bennett@example.test", "standard"),
    ("C016", "Mateo Silva", "mateo.silva@example.test", "standard"),
    ("C017", "Ingrid Larsen", "ingrid.larsen@example.test", "standard"),
    ("C018", "Omar Haddad", "omar.haddad@example.test", "standard"),
    ("C019", "Grace Kim", "grace.kim@example.test", "standard"),
    ("C020", "Victor Novak", "victor.novak@example.test", "standard"),
]

# id, name, price, category, refundable
PRODUCTS = [
    ("P001", "Ceramic Mug Set (4 pcs)", 34.00, "kitchen", 1),
    ("P002", "Stainless Water Bottle 750ml", 22.50, "outdoor", 1),
    ("P003", "Wool Throw Blanket", 59.00, "home", 1),
    ("P004", "Bamboo Cutting Board", 27.00, "kitchen", 1),
    ("P005", "LED Desk Lamp", 41.90, "home", 1),
    ("P006", "Canvas Backpack 24L", 64.00, "outdoor", 1),
    ("P007", "Cotton Bath Towel Set", 38.00, "home", 1),
    ("P008", "Trail Running Socks (3 pairs)", 18.00, "apparel", 1),
    ("P009", "Insulated Lunch Box", 29.50, "kitchen", 1),
    ("P010", "Linen Shirt", 52.00, "apparel", 1),
    ("P011", "Bluetooth Speaker Mini", 45.00, "electronics", 1),
    ("P012", "Yoga Mat 6mm", 31.00, "outdoor", 1),
    ("P013", "Scented Candle Trio", 24.00, "home", 1),
    ("P014", "Reusable Silicone Earplugs (hygiene item)", 9.90, "hygiene", 0),
    ("P015", "Electric Toothbrush Heads 4-pack (hygiene item)", 14.50, "hygiene", 0),
]

# Planted orders: id, customer, status, ordered_days_ago, delivered_days_ago, items [(pid, qty)]
PLANTED = [
    ("NW-1001", "C003", "damage_reported", 9, 5, [("P001", 1), ("P007", 1)]),
    ("NW-1002", "C004", "delivered", 52, 45, [("P006", 1)]),
    ("NW-1003", "C005", "in_transit", 3, None, [("P011", 1), ("P012", 1)]),
    ("NW-1004", "C006", "delivered", 14, 10, [("P005", 1), ("P014", 2), ("P015", 1)]),
    ("NW-1005", "C002", "refunded", 25, 21, [("P010", 1)]),
    ("NW-1006", "C002", "refunded", 18, 14, [("P008", 2)]),
    ("NW-1007", "C002", "refunded", 9, 5, [("P013", 2)]),
    ("NW-1008", "C001", "delivered", 12, 8, [("P003", 1), ("P009", 1)]),
]


def build_rows() -> dict[str, list[tuple]]:
    price = {p[0]: p[2] for p in PRODUCTS}
    rows: dict[str, list[tuple]] = {
        "customers": [(*c, iso(random.Random(c[0]).randint(60, 400))) for c in CUSTOMERS],
        "products": list(PRODUCTS),
        "orders": [],
        "order_items": [],
    }

    def add_order(oid, cid, status, ordered, delivered, items):
        total = round(sum(price[p] * q for p, q in items), 2)
        rows["orders"].append((oid, cid, status, total, iso(ordered),
                               iso(delivered) if delivered is not None else None))
        rows["order_items"] += [(oid, p, q, price[p]) for p, q in items]

    for o in PLANTED:
        add_order(*o)
    rng = random.Random(42)
    for number in range(1009, 1051):
        cid = rng.choice([c[0] for c in CUSTOMERS if c[0] != "C002"])
        items = [(p, rng.randint(1, 2)) for p in rng.sample(list(price), rng.randint(1, 3))]
        age = rng.randint(2, 120)
        status = "in_transit" if age <= 4 else rng.choice(["delivered"] * 7 + ["cancelled"])
        delivered = None if status in ("in_transit", "cancelled") else max(age - 4, 0)
        add_order(f"NW-{number}", cid, status, age, delivered, items)
    return rows


def seed(target: str) -> None:
    """Reset and fill a database. `target` is a SQLite path or a postgresql:// URL."""
    from .db import connect

    if not target.startswith(("postgresql://", "postgres://")) and os.path.exists(target):
        os.remove(target)
    db = connect(target)
    db.reset_schema()
    for table, rows in build_rows().items():
        marks = ",".join("?" * len(rows[0]))
        for r in rows:
            db.run(f"INSERT INTO {table} VALUES ({marks})", r)
    db.commit()
    db.close()


def main() -> None:
    target = os.environ.get("DATABASE_URL") or os.environ.get("NORTHWIND_DB", "northwind.db")
    seed(target)
    from .db import connect

    db = connect(target)
    counts = {t: db.run(f"SELECT count(*) AS n FROM {t}")[0]["n"]
              for t in ("customers", "products", "orders", "order_items")}
    db.close()
    shown = target.split("@")[-1] if "@" in target else target
    print(f"Seeded {shown}: {counts}")


if __name__ == "__main__":
    main()
