"""Bearer-token tiers over HTTP, the audit trail, and retry behaviour."""
import json
import os
import socket
import subprocess
import sys
import time

import anyio
import httpx
import pytest
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

from northwind import agent, auth

TOKENS = {"read": "tok-read-aaa", "write": "tok-write-bbb", "sensitive": "tok-sens-ccc"}


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def http_server(db):
    """The MCP server over HTTP with a 'sensitive' ceiling, so each token's own tier decides."""
    port = _free_port()
    env = {**os.environ, "NORTHWIND_TIER": "sensitive", "PYTHONPATH": "src",
           **{auth.token_env(t): v for t, v in TOKENS.items()}}
    proc = subprocess.Popen([sys.executable, "-m", "northwind.server", "--transport",
                             "streamable-http", "--port", str(port)], env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(100):
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", port)) == 0:
                break
        time.sleep(0.2)
    yield f"http://127.0.0.1:{port}/mcp"
    proc.terminate()
    proc.wait(timeout=10)


async def _call(url, token, tool, args):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    async with streamablehttp_client(url, headers=headers) as (r, w, _), ClientSession(r, w) as s:
        await s.initialize()
        return await s.call_tool(tool, args)


REFUND = {"order_id": "NW-1001", "amount": 5, "reason": "damaged"}


def test_missing_and_wrong_token_are_rejected_with_401(http_server):
    for headers in ({}, {"Authorization": "Bearer nope"}, {"Authorization": "Basic abc"}):
        r = httpx.post(http_server, headers=headers, json={})
        assert r.status_code == 401


def test_read_token_cannot_call_a_write_tool(http_server):
    res = anyio.run(_call, http_server, TOKENS["read"], "create_refund_request", REFUND)
    assert res.isError and "requires the 'write' tier" in res.content[0].text
    ok = anyio.run(_call, http_server, TOKENS["read"], "get_order", {"order_id": "NW-1001"})
    assert not ok.isError


def test_write_token_creates_requests_but_cannot_execute(http_server):
    res = anyio.run(_call, http_server, TOKENS["write"], "create_refund_request", REFUND)
    assert not res.isError
    rid = json.loads(res.content[0].text)["request_id"]
    denied = anyio.run(_call, http_server, TOKENS["write"], "execute_refund",
                       {"request_id": rid})
    assert denied.isError and "requires the 'sensitive' tier" in denied.content[0].text


def test_token_never_exceeds_the_server_ceiling(db):
    assert auth.ceiling("sensitive", "write") == "write"
    assert auth.ceiling("read", "sensitive") == "read"


def test_denied_and_write_calls_are_audited(http_server, db):
    anyio.run(_call, http_server, TOKENS["read"], "create_refund_request", REFUND)
    anyio.run(_call, http_server, TOKENS["write"], "create_refund_request", REFUND)
    from northwind import server
    server.reset_store()
    rows = server.get_store().list_audit()
    outcomes = {(r["actor"], r["action"], r["outcome"]) for r in rows}
    assert ("token:read", "tool:create_refund_request", "denied") in outcomes
    assert ("token:write", "tool:create_refund_request", "ok") in outcomes
    assert all("damaged" not in r["target"] for r in rows)  # free text is never stored


def test_server_refuses_to_start_http_without_tokens(db):
    env = {k: v for k, v in os.environ.items() if not k.startswith("NORTHWIND_TOKEN_")}
    r = subprocess.run([sys.executable, "-m", "northwind.server", "--transport",
                        "streamable-http", "--port", str(_free_port())], env={**env, "PYTHONPATH": "src"},
                       capture_output=True, text=True, timeout=60, check=False)
    assert r.returncode != 0 and "without tokens" in (r.stderr + r.stdout)


class Flaky:
    def __init__(self, fails):
        self.fails, self.calls = fails, 0

    async def ainvoke(self, args):
        self.calls += 1
        if self.calls <= self.fails:
            raise ConnectionError("down")
        return [{"type": "text", "text": json.dumps({"order_id": "NW-1"})}]


def test_transient_failures_are_retried(monkeypatch):
    monkeypatch.setattr(agent, "RETRY_BASE_S", 0.01)
    tool = Flaky(fails=2)
    ok, _, data = anyio.run(agent.call_with_retry, {"t": tool}, "t", {})
    assert ok and data["order_id"] == "NW-1" and tool.calls == 3


def test_persistent_failure_is_reported_honestly_after_three_attempts(monkeypatch):
    monkeypatch.setattr(agent, "RETRY_BASE_S", 0.01)
    tool = Flaky(fails=99)
    ok, text, _ = anyio.run(agent.call_with_retry, {"t": tool}, "t", {})
    assert not ok and tool.calls == 3 and "have not changed anything" in text


def test_server_refusals_are_not_retried(monkeypatch):
    class Refusing:
        calls = 0

        async def ainvoke(self, args):
            self.calls += 1
            return [{"type": "text", "text": "Error executing tool x: [outside_window] no"}]

    tool = Refusing()
    ok, _, _ = anyio.run(agent.call_with_retry, {"t": tool}, "t", {})
    assert not ok and tool.calls == 1
