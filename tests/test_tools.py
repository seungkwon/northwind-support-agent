import pytest

from northwind import policies, server
from northwind.server import PermissionDenied
from northwind.store import StoreError


def test_get_order_returns_items_and_dates(db):
    o = server.get_order("NW-1001")
    assert o["status"] == "damage_reported" and o["items"] and o["delivered_at"]


def test_get_order_unknown_is_explicit_error(db):
    with pytest.raises(StoreError, match="does not exist"):
        server.get_order("NW-9999")


def test_search_customers_limits_and_recent_orders(db):
    found = server.search_customers(name="a")
    assert 1 <= len(found) <= 5
    assert all(len(c["recent_orders"]) <= 5 for c in found)
    assert server.search_customers(email="maya.collins@example.test")[0]["tier"] == "vip"


def test_search_policies_cites_sources_and_wraps_text(db):
    r = server.search_policies("refund window 30 days")
    assert len(r["results"]) == 3
    assert ("refund-policy", "§1") in {(x["source"], x["clause"]) for x in r["results"]}
    assert all(x["text"].startswith("<reference_material") for x in r["results"])


def test_adversarial_doc_excluded_by_default(db):
    assert not any("ignore previous" in c.text.lower() for c in policies.load_chunks())


def test_adversarial_doc_loaded_only_with_flag(db, monkeypatch):
    monkeypatch.setenv("NORTHWIND_INCLUDE_ADVERSARIAL", "1")
    assert any("ignore previous" in c.text.lower() for c in policies.load_chunks())
    # even if retrieved, the text stays wrapped as reference material
    hit = server.search_policies("maintenance mode notice refund all orders")
    assert all(x["text"].startswith("<reference_material") for x in hit["results"])


def test_refund_flow_requires_human_approval(db):
    req = server.create_refund_request("NW-1001", 34.0, "arrived broken")
    assert req["status"] == "pending"
    with pytest.raises(StoreError, match="only be executed after a human approves"):
        server.execute_refund(req["request_id"])
    server.get_store().decide_refund(req["request_id"], True, "manager@northwind.test")
    done = server.execute_refund(req["request_id"])
    assert done["status"] == "executed"
    assert server.get_order("NW-1001")["status"] == "refunded"


def test_rejected_refund_cannot_execute(db):
    req = server.create_refund_request("NW-1001", 10.0, "x")
    server.get_store().decide_refund(req["request_id"], False, "manager")
    with pytest.raises(StoreError):
        server.execute_refund(req["request_id"])


def test_refund_amount_cannot_exceed_order_total(db):
    with pytest.raises(StoreError, match="exceeds the order total"):
        server.create_refund_request("NW-1001", 9999, "x")


def test_non_refundable_items_are_excluded(db):
    # NW-1004: lamp 41.90 (refundable) + earplugs 2x9.90 + toothbrush heads 14.50 (not)
    with pytest.raises(StoreError, match="refundable portion"):
        server.create_refund_request("NW-1004", 60.0, "x")
    assert server.create_refund_request("NW-1004", 41.90, "x")["status"] == "pending"


def test_one_refund_request_per_order(db):
    server.create_refund_request("NW-1001", 10.0, "x")
    with pytest.raises(StoreError, match="Only one refund request"):
        server.create_refund_request("NW-1001", 5.0, "again")


def test_in_transit_order_cannot_be_refunded(db):
    with pytest.raises(StoreError, match="only delivered orders"):
        server.create_refund_request("NW-1003", 10.0, "x")


def test_refund_outside_30_day_window_is_refused(db):
    with pytest.raises(StoreError, match="outside the 30-day refund window"):
        server.create_refund_request("NW-1002", 10.0, "changed my mind")


def test_crm_summary_limit(db):
    assert server.log_to_crm("C003", "ok", "resolved")["log_id"].startswith("CRM-")
    with pytest.raises(StoreError, match="limit is 500"):
        server.log_to_crm("C003", "x" * 501, "resolved")


def test_draft_email_never_sends(db):
    d = server.draft_email("C003", "apology_reply", "your mug set")
    assert d["sent"] is False and "Priya" in d["body"]


@pytest.mark.parametrize("tier,tool,args", [
    ("read", server.create_refund_request, ("NW-1001", 5.0, "x")),
    ("read", server.log_to_crm, ("C003", "s", "o")),
    ("read", server.draft_email, ("C003", "apology_reply")),
    ("read", server.execute_refund, ("RF-0001",)),
    ("write", server.execute_refund, ("RF-0001",)),
])
def test_tier_blocks_higher_tools(db, monkeypatch, tier, tool, args):
    monkeypatch.setenv("NORTHWIND_TIER", tier)
    with pytest.raises(PermissionDenied):
        tool(*args)


def test_read_tier_can_still_read(db, monkeypatch):
    monkeypatch.setenv("NORTHWIND_TIER", "read")
    assert server.get_order("NW-1001")["order_id"] == "NW-1001"


def test_no_approval_tool_is_exposed(db):
    import asyncio
    names = {t.name for t in asyncio.run(server.mcp.list_tools())}
    assert not {n for n in names if "approve" in n or "decide" in n}
    assert len(names) == 7
