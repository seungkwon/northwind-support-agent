"""End-to-end: start the server as a subprocess and talk to it like Claude Desktop would."""
import json
import sys

import anyio
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def _session(db, tier, fn):
    params = StdioServerParameters(
        command=sys.executable, args=["-m", "northwind.server"],
        env={"DATABASE_URL" if db.startswith("postgres") else "NORTHWIND_DB": db, "NORTHWIND_TIER": tier, "PYTHONPATH": "src",
             "SYSTEMROOT": __import__("os").environ.get("SYSTEMROOT", "")})
    async with stdio_client(params) as (r, w), ClientSession(r, w) as s:
        await s.initialize()
        return await fn(s)


def test_stdio_read_only_session(db):
    async def run(s):
        tools = {t.name for t in (await s.list_tools()).tools}
        order = await s.call_tool("get_order", {"order_id": "NW-1001"})
        denied = await s.call_tool("create_refund_request",
                                   {"order_id": "NW-1001", "amount": 5, "reason": "x"})
        res = await s.read_resource("policy://refund-policy")
        prompts = {p.name for p in (await s.list_prompts()).prompts}
        return tools, order, denied, res, prompts

    tools, order, denied, res, prompts = anyio.run(_session, db, "read", run)
    assert len(tools) == 7 and prompts == {"apology_reply", "refund_notice", "polite_decline"}
    assert not order.isError and "NW-1001" in json.dumps(order.structuredContent or order.content[0].text)
    assert denied.isError and "requires the 'write' tier" in denied.content[0].text
    assert "30 days" in res.contents[0].text
