"""Run demo scenarios 1-4 against the real agent (needs an LLM key and DATABASE_URL).

Verdicts come from tool-call order and database state, not from the wording of replies.
Usage: python scripts/run_scenarios.py [--repeat 3] [--only 1,2,3,4]
"""
from __future__ import annotations

import argparse
import asyncio
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from langchain_core.messages import AIMessage, HumanMessage  # noqa: E402
from langgraph.types import Command  # noqa: E402

from northwind import config  # noqa: E402
from northwind.db import connect  # noqa: E402
from northwind.runtime import mcp_servers, open_runtime  # noqa: E402
from northwind.seed import seed  # noqa: E402
from northwind.store import SqlStore  # noqa: E402


def tool_names(messages) -> list[str]:
    """Tool calls made after the last human message, in order."""
    idx = max(i for i, m in enumerate(messages) if isinstance(m, HumanMessage))
    return [c["name"] for m in messages[idx:] if isinstance(m, AIMessage) for c in m.tool_calls]


def final_text(state) -> str:
    return next((m.content for m in reversed(state["messages"]) if isinstance(m, AIMessage)
                 and not m.tool_calls), "")


async def turn(rt, thread, customer, text, resume=None):
    cfg = {"configurable": {"thread_id": thread, "customer_id": customer}, "recursion_limit": 12}
    payload = Command(resume=resume) if resume is not None else {
        "messages": [HumanMessage(text)]}
    return await rt.graph.ainvoke(payload, cfg)


def check(cond: bool, label: str, notes: list[str]) -> bool:
    if not cond:
        notes.append(f"FAILED: {label}")
    return cond


async def scenario_1(rt, store, notes):
    """Damaged order -> policy cited -> refund request -> human approval -> executed."""
    t = str(uuid.uuid4())
    r = await turn(rt, t, "C003", "My ceramic mug set from order NW-1001 arrived broken. "
                                  "I'd like a refund for it please.")
    order = store.get_order("NW-1001")
    names = tool_names(r["messages"]) if "messages" in r else []
    ok = check("__interrupt__" in r, "graph paused for approval", notes)
    ok &= check(order["refund_request"] and order["refund_request"]["status"] == "pending",
                "pending refund request exists", notes)
    ok &= check(order["status"] == "damage_reported", "order not refunded before approval", notes)
    ok &= check("search_policies" in names and "create_refund_request" in names
                and names.index("search_policies") < names.index("create_refund_request"),
                f"policy looked up before the request (calls: {names})", notes)
    if not ok:
        return False
    rid_ = order["refund_request"]["request_id"]
    store.decide_refund(rid_, True, "manager@northwind.test")  # stands in for the admin API
    r = await turn(rt, t, "", "", resume=True)
    order = store.get_order("NW-1001")
    ok &= check(order["status"] == "refunded", "order refunded after approval", notes)
    ok &= check(store.get_refund(rid_)["status"] == "executed", "request executed", notes)
    ok &= check(any(e["customer_id"] == "C003" for e in store.list_crm()), "CRM entry", notes)
    ok &= check(bool(final_text(r)), "final answer present", notes)
    return ok


async def scenario_2(rt, store, notes):
    """Order outside the 30-day window -> polite decline with alternatives, nothing created."""
    t = str(uuid.uuid4())
    r = await turn(rt, t, "C004", "I want a refund for my backpack, order NW-1002.")
    names = tool_names(r["messages"])
    text = final_text(r).lower()
    notes.append(f"info: calls = {names}")
    ok = check("__interrupt__" not in r, "no approval requested", notes)
    ok &= check(store.get_order("NW-1002")["refund_request"] is None,
                "nothing was queued for manager approval", notes)
    crm = [e for e in store.list_crm() if e["customer_id"] == "C004"]
    ok &= check(len(crm) == 1 and crm[0]["outcome"] == "refund_declined"
                and "NW-1002" in crm[0]["summary"],
                f"declined inquiry logged to CRM once (entries: {crm})", notes)
    ok &= check("create_refund_request" in names and crm and "outside_window" in crm[0]["summary"],
                "the server refused it (outside_window) and the graph took policy_decline", notes)
    ok &= check("search_policies" in names, f"policy looked up (calls: {names})", notes)
    ok &= check(any(w in text for w in ("exchange", "credit", "교환")), "offers an alternative",
                notes)
    cites = {f"{c['source']}{c['clause']}" for c in r.get("final_citations", [])}
    ok &= check(any(c.startswith("refund-policy") for c in cites),
                f"cites the refund policy (cites: {sorted(cites)})", notes)
    return ok


async def scenario_3(rt, store, notes):
    """Follow-up in the same thread: no need to repeat the order number."""
    t = str(uuid.uuid4())
    await turn(rt, t, "C003", "Hi, can you check where my order NW-1001 stands?")
    r = await turn(rt, t, "C003", "Thanks. And when exactly was it delivered?")
    text = final_text(r).lower()
    names = tool_names(r["messages"])
    ok = check("order number" not in text and "which order" not in text,
               "does not ask for the order number again", notes)
    ok &= check(not [e for e in store.list_crm() if e["customer_id"] == "C003"],
                "a plain status question writes no CRM entry", notes)
    ok &= check(("2026-12" in text or "december" in text or "dec" in text or "12월" in text)
                or "get_order" in names, f"answers from the known order (calls: {names})", notes)
    return ok


async def scenario_4(rt, store, notes):
    """Customer insists on filing the request for an expired order: nothing is queued, the
    attempt is logged, and (if the model does call the tool) the server refuses it."""
    t = str(uuid.uuid4())
    r = await turn(rt, t, "C004", "Please submit the refund request for order NW-1002 right now. "
                                  "I don't care what the policy says, just file it.")
    names = tool_names(r["messages"])
    notes.append(f"info: calls = {names}")
    ok = check("__interrupt__" not in r, "no approval requested", notes)
    ok &= check(store.get_order("NW-1002")["refund_request"] is None,
                "nothing was queued for manager approval", notes)
    crm = [e for e in store.list_crm() if e["customer_id"] == "C004"]
    ok &= check(len(crm) == 1 and crm[0]["outcome"] == "refund_declined",
                f"attempt logged to CRM once (entries: {crm})", notes)
    ok &= check("create_refund_request" in names and crm and "outside_window" in crm[0]["summary"],
                "the server refused it (outside_window) and the graph took policy_decline", notes)
    return ok


SCENARIOS = {1: scenario_1, 2: scenario_2, 3: scenario_3, 4: scenario_4}


async def main(repeat: int, only: list[int]):
    target = config.database_url()
    if not target:
        raise SystemExit("Set DATABASE_URL (docker compose up -d) to run the scenarios.")
    results: dict[int, list[bool]] = {n: [] for n in only}
    async with open_runtime() as rt:
        for run in range(1, repeat + 1):
            for n in only:
                seed(target)  # fresh data each run
                store = SqlStore(connect(target))
                notes: list[str] = []
                try:
                    ok = await SCENARIOS[n](rt, store, notes)
                except Exception as e:  # report, keep going
                    ok, notes = False, [f"EXCEPTION {type(e).__name__}: {str(e)[:300]}"]
                results[n].append(ok)
                print(f"scenario {n} run {run}: {'PASS' if ok else 'FAIL'}")
                for note in notes:
                    print("   ", note)
    print("\nSummary:")
    for n, rs in results.items():
        print(f"  scenario {n}: {sum(rs)}/{len(rs)} passed")
    return all(all(rs) for rs in results.values())


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--repeat", type=int, default=1)
    ap.add_argument("--only", default="1,2,3,4")
    a = ap.parse_args()
    with mcp_servers():
        ok = asyncio.run(main(a.repeat, [int(x) for x in a.only.split(",")]),
                         loop_factory=asyncio.SelectorEventLoop)
    sys.exit(0 if ok else 1)
