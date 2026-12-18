import json
import time
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from northwind import server
from northwind.api import create_app


class FakeGraph:
    def __init__(self):
        self.resumed = []

    async def astream(self, payload, config, stream_mode):
        yield {"classify": {"intent": "order_inquiry"}}
        yield {"agent": {"messages": [AIMessage(content="", tool_calls=[
            {"name": "get_order", "args": {"order_id": "NW-1001"}, "id": "c1"}])]}}
        yield {"tools": {"messages": [ToolMessage(content='{"status": "ok"}', tool_call_id="c1",
                                                  name="get_order", status="success")]}}
        yield {"respond": {"messages": [AIMessage(content="Your order is on its way.",
                                                  additional_kwargs={"citations": []})]}}

    next_nodes: tuple = ()

    async def aget_state(self, config):
        return SimpleNamespace(values={"messages": [HumanMessage("hi"), AIMessage("Hello!")]},
                               tasks=[], next=self.next_nodes)

    async def ainvoke(self, payload, config):
        self.resumed.append(config["configurable"]["thread_id"])


@pytest.fixture()
def client(db, monkeypatch):
    graph = FakeGraph()

    @asynccontextmanager
    async def fake_runtime():
        yield SimpleNamespace(graph=graph)

    monkeypatch.setenv("ADMIN_TOKEN", "test-admin-token")
    with TestClient(create_app(fake_runtime)) as c:
        c.graph = graph
        yield c


def parse(text):
    return [(b.split("\n")[0][7:], json.loads(b.split("\n")[1][6:]))
            for b in text.strip().split("\n\n") if b]


CUSTOMER = {"X-Customer-Id": "C003"}
ADMIN = {"Authorization": "Bearer test-admin-token"}


def test_health_and_demo_customers(client):
    assert client.get("/health").json()["status"] == "ok"
    customers = client.get("/demo/customers").json()
    assert len(customers) == 20 and {"id", "name", "tier"} <= set(customers[0])


def test_chat_requires_a_known_customer(client):
    assert client.post("/chat", json={"message": "hi"}).status_code == 401
    assert client.post("/chat", json={"message": "hi"},
                       headers={"X-Customer-Id": "C999"}).status_code == 401


def test_chat_streams_events_in_order(client):
    r = client.post("/chat", json={"message": "Where is NW-1001?"}, headers=CUSTOMER)
    names = [e for e, _ in parse(r.text)]
    assert r.headers["content-type"].startswith("text/event-stream")
    assert names == ["start", "node", "node", "tool_start", "node", "tool_end", "node",
                     "message", "done"]
    events = dict((e, d) for e, d in parse(r.text))
    assert events["tool_start"]["name"] == "get_order"
    assert events["tool_end"]["ok"] is True and "headline" in events["tool_end"]
    assert events["message"]["text"] == "Your order is on its way."


def test_chat_rejects_bad_input(client):
    assert client.post("/chat", json={"message": ""}, headers=CUSTOMER).status_code == 422
    assert client.post("/chat", json={"message": "x" * 2001},
                       headers=CUSTOMER).status_code == 422


def test_thread_belongs_to_its_customer(client):
    tid = parse(client.post("/chat", json={"message": "hi"}, headers=CUSTOMER).text)[0][1][
        "thread_id"]
    assert client.get(f"/threads/{tid}", headers=CUSTOMER).json()["status"] == "idle"
    assert client.get(f"/threads/{tid}", headers={"X-Customer-Id": "C004"}).status_code == 404
    assert client.post("/chat", json={"message": "hi", "thread_id": tid},
                       headers={"X-Customer-Id": "C004"}).status_code == 404


def test_admin_requires_the_token(client, monkeypatch):
    assert client.get("/admin/refunds").status_code == 401
    assert client.get("/admin/refunds", headers={"Authorization": "Bearer nope"}).status_code == 401
    assert client.get("/admin/refunds", headers=CUSTOMER).status_code == 401
    assert client.get("/admin/refunds", headers=ADMIN).status_code == 200
    monkeypatch.delenv("ADMIN_TOKEN")
    assert client.get("/admin/refunds", headers=ADMIN).status_code == 503


def test_customer_cannot_decide_a_refund(client):
    req = server.create_refund_request("NW-1001", 10.0, "x")
    r = client.post(f"/admin/refunds/{req['request_id']}/decision", json={"approve": True},
                    headers=CUSTOMER)
    assert r.status_code == 401
    assert server.get_store().get_refund(req["request_id"])["status"] == "pending"


def test_admin_lists_and_decides_and_resumes_the_thread(client):
    req = server.create_refund_request("NW-1001", 34.0, "arrived broken")
    client.app.state.db.run("INSERT INTO api_pending VALUES (?,?,?)",
                            (req["request_id"], "thread-1", "C003"))
    client.app.state.db.commit()

    rows = client.get("/admin/refunds?status=pending", headers=ADMIN).json()
    assert rows[0]["request_id"] == req["request_id"]
    assert rows[0]["customer"]["name"] == "Priya Nair" and rows[0]["order"]["items"]

    r = client.post(f"/admin/refunds/{req['request_id']}/decision",
                    json={"approve": True}, headers=ADMIN)
    assert r.status_code == 200 and r.json()["status"] == "approved" and r.json()["resuming"]
    for _ in range(20):  # the resume runs as a background task
        if client.graph.resumed:
            break
        time.sleep(0.05)
        client.get("/health")
    assert client.graph.resumed == ["thread-1"]

    again = client.post(f"/admin/refunds/{req['request_id']}/decision",
                        json={"approve": False}, headers=ADMIN)
    assert again.status_code == 409


def test_admin_crm_and_unknown_refund(client):
    server.log_to_crm("C003", "note", "resolved")
    assert client.get("/admin/crm", headers=ADMIN).json()[0]["customer_id"] == "C003"
    r = client.post("/admin/refunds/RF-9999/decision", json={"approve": True}, headers=ADMIN)
    assert r.status_code == 404


def test_tool_headlines_are_short_and_carry_refusal_codes():
    from northwind.api import tool_headline

    assert tool_headline("get_order", True, '{"status": "damage_reported", "total": 72.0}')[
        "headline"] == "damage reported · $72.00"
    refused = tool_headline(
        "create_refund_request", False,
        "Error executing tool create_refund_request: [outside_window] Order NW-1002 was "
        "delivered 45 days ago, outside the 30-day refund window (refund policy, section 1).")
    assert refused["code"] == "outside_window" and "45 days ago" in refused["headline"]
    assert "[" not in refused["headline"]
    # unexpected shapes fall back to the raw text instead of raising
    assert tool_headline("get_order", True, '{"status": "ok"}')["headline"] == '{"status": "ok"}'
    assert tool_headline("get_order", True, "not json")["headline"] == "not json"


def test_thread_is_working_not_idle_while_the_graph_still_runs(client):
    tid = parse(client.post("/chat", json={"message": "hi"}, headers=CUSTOMER).text)[0][1][
        "thread_id"]
    client.graph.next_nodes = ("execute",)  # decision recorded, graph resumed, reply not written
    assert client.get(f"/threads/{tid}", headers=CUSTOMER).json()["status"] == "working"
    r = client.post("/chat", json={"message": "again", "thread_id": tid}, headers=CUSTOMER)
    assert r.status_code == 409
    client.graph.next_nodes = ()
    assert client.get(f"/threads/{tid}", headers=CUSTOMER).json()["status"] == "idle"
