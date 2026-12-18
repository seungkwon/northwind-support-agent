"""FastAPI layer: customer chat (SSE), thread lookup and the admin approval endpoints.

The web UI talks only to this API. The agent reaches data only through the MCP servers.
Approval lives here, behind an admin token, and is never exposed to the model as a tool.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import secrets
import sys
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.types import Command
from pydantic import BaseModel, Field

from . import config
from .db import connect
from .logs import setup_logging
from .store import SqlStore, StoreError, now_iso

log = logging.getLogger("northwind.api")

NODE_LABELS = {
    "classify": "Understanding the request", "agent": "Thinking", "tools": "Using tools",
    "approval_gate": "Waiting for a manager", "execute": "Executing the refund",
    "manager_declined": "Preparing alternatives", "policy_decline": "Checking policy limits",
    "respond": "Writing the reply",
}


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    thread_id: str | None = Field(default=None, max_length=64)


class Decision(BaseModel):
    approve: bool
    note: str = Field(default="", max_length=300)


def sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"


def short(text: str, n: int = 240) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= n else text[: n - 1] + "…"


def tool_headline(name: str, ok: bool, text: str) -> dict:
    """A one-line, human-readable result for the timeline (plus the refusal code on errors)."""
    if not ok:
        msg = text.removeprefix(f"Error executing tool {name}: ").removeprefix("Error: ")
        m = re.match(r"\[(\w+)\]\s*(.*)", msg, flags=re.S)
        return {"headline": short(m.group(2) if m else msg, 160), "code": m.group(1) if m else None}
    try:  # display-only: never let a summary break the stream
        data = json.loads(text)
        if name == "get_order":
            line = f"{data['status'].replace('_', ' ')} · ${data['total']:.2f}"
        elif name == "search_policies":
            line = ", ".join(f"{r['source']} {r['clause']}" for r in data["results"])
        elif name == "create_refund_request":
            line = f"{data['request_id']} · ${data['amount']:.2f} · pending approval"
        elif name == "search_customers":
            line = f"{len(data)} match(es)"
        else:
            line = short(text, 120)
    except (ValueError, KeyError, TypeError):
        line = short(text, 120)
    return {"headline": line, "code": None}


def create_app(runtime_factory=None) -> FastAPI:
    """`runtime_factory` is an async context manager yielding an object with `.graph`.
    Tests pass a fake; production uses runtime.open_runtime."""
    if runtime_factory is None:
        from .runtime import open_runtime as runtime_factory  # noqa: PLC0415

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        target = config.database_url() or os.environ.get("NORTHWIND_DB", "northwind.db")
        db = connect(target)
        app.state.db = db
        app.state.store = SqlStore(db)
        app.state.tasks = set()
        async with runtime_factory() as rt:
            app.state.graph = rt.graph
            yield
        db.close()

    app = FastAPI(title="Northwind Support Agent API", version="0.1.0", lifespan=lifespan)
    origins = os.environ.get(
        "WEB_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000").split(",")
    app.add_middleware(CORSMiddleware, allow_origins=[o.strip() for o in origins],
                       allow_methods=["*"], allow_headers=["*"])

    # ---- auth ----------------------------------------------------------------------
    def customer(x_customer_id: str = Header(default="")) -> str:
        """Demo session: the UI picks a seeded customer. Replaced by real tokens in the auth
        work. Safe here only because every record is synthetic."""
        try:
            app.state.store.get_customer(x_customer_id.strip())
        except StoreError:
            raise HTTPException(401, "Unknown or missing X-Customer-Id.") from None
        return x_customer_id.strip()

    def admin(authorization: str = Header(default="")) -> str:
        expected = os.environ.get("ADMIN_TOKEN", "")
        if not expected:
            raise HTTPException(503, "Admin endpoints are disabled: ADMIN_TOKEN is not set.")
        given = authorization.removeprefix("Bearer ").strip()
        if not secrets.compare_digest(given.encode(), expected.encode()):
            app.state.store.record_audit("anonymous", "admin_auth", "admin API", "denied",
                                         "invalid admin token")
            raise HTTPException(401, "Invalid admin token.")
        return "admin"

    # ---- helpers -------------------------------------------------------------------
    def owner_of(thread_id: str) -> str | None:
        rows = app.state.db.run("SELECT customer_id FROM api_threads WHERE thread_id = ?",
                                (thread_id,))
        return rows[0]["customer_id"] if rows else None

    def cfg(thread_id: str, customer_id: str) -> dict:
        return {"configurable": {"thread_id": thread_id, "customer_id": customer_id},
                "recursion_limit": 12}

    async def thread_view(thread_id: str, customer_id: str) -> dict:
        state = await app.state.graph.aget_state(cfg(thread_id, customer_id))
        values = state.values or {}
        messages = []
        for m in values.get("messages", []):
            if isinstance(m, HumanMessage):
                messages.append({"role": "user", "text": m.content})
            elif isinstance(m, AIMessage) and m.content and not m.tool_calls:
                messages.append({"role": "assistant", "text": m.content,
                                 "citations": m.additional_kwargs.get("citations", [])})
        waiting = any(getattr(t, "interrupts", None) for t in (state.tasks or ()))
        pending = values.get("pending_refund") if waiting else None
        refund = None
        if pending:
            try:
                refund = app.state.store.get_refund(pending["request_id"])
            except StoreError:
                refund = None
        latest = app.state.db.run(
            "SELECT request_id FROM api_pending WHERE thread_id = ? ORDER BY request_id DESC",
            (thread_id,))
        decided = None
        if latest:
            try:
                decided = app.state.store.get_refund(latest[0]["request_id"])
            except StoreError:
                decided = None
        # `next` is non-empty while the graph still has work to do. Without this, the moment
        # after a manager decides would look "idle" although the reply is not written yet.
        working = bool(getattr(state, "next", ())) and not waiting
        status = "awaiting_approval" if waiting else "working" if working else "idle"
        return {"thread_id": thread_id, "status": status,
                "messages": messages, "pending_refund": refund, "refund": decided}

    # ---- public --------------------------------------------------------------------
    @app.get("/health")
    async def health() -> dict:
        return {"status": "ok", "time": now_iso()}

    @app.get("/demo/customers")
    async def demo_customers() -> list[dict]:
        rows = app.state.db.run("SELECT id, name, tier FROM customers ORDER BY id")
        return [dict(r) for r in rows]

    # ---- customer ------------------------------------------------------------------
    @app.post("/chat")
    async def chat(req: ChatRequest, customer_id: str = Depends(customer)):
        thread_id = req.thread_id or str(uuid.uuid4())
        owner = owner_of(thread_id)
        if owner and owner != customer_id:
            raise HTTPException(404, "Thread not found.")
        if owner is None:
            app.state.db.run("INSERT INTO api_threads VALUES (?,?,?)",
                             (thread_id, customer_id, now_iso()))
            app.state.db.commit()
        else:
            current = (await thread_view(thread_id, customer_id))["status"]
            if current == "awaiting_approval":
                raise HTTPException(409, "This conversation is waiting for a manager's decision.")
            if current == "working":
                raise HTTPException(409, "The previous request is still being processed.")

        async def events() -> AsyncIterator[str]:
            yield sse("start", {"thread_id": thread_id})
            try:
                async for chunk in app.state.graph.astream(
                        {"messages": [HumanMessage(req.message)]}, cfg(thread_id, customer_id),
                        stream_mode="updates"):
                    for node, update in chunk.items():
                        if node == "__interrupt__":
                            payload = update[0].value
                            app.state.db.run(
                                "INSERT INTO api_pending VALUES (?,?,?) "
                                "ON CONFLICT (request_id) DO NOTHING",
                                (payload["request_id"], thread_id, customer_id))
                            app.state.db.commit()
                            yield sse("approval_required", payload)
                            continue
                        yield sse("node", {"node": node, "label": NODE_LABELS.get(node, node)})
                        for m in (update or {}).get("messages", []) or []:
                            if isinstance(m, AIMessage) and m.tool_calls:
                                for c in m.tool_calls:
                                    yield sse("tool_start", {"id": c["id"], "name": c["name"],
                                                             "args": c["args"]})
                            elif isinstance(m, ToolMessage):
                                ok = m.status != "error"
                                yield sse("tool_end", {
                                    "id": m.tool_call_id, "name": m.name, "ok": ok,
                                    **tool_headline(m.name, ok, str(m.content))})
                            elif isinstance(m, AIMessage) and node == "respond":
                                yield sse("message", {
                                    "text": m.content,
                                    "citations": m.additional_kwargs.get("citations", [])})
                yield sse("done", {"thread_id": thread_id})
            except Exception as e:  # report to the client, never crash the stream silently
                log.exception("chat failed")
                yield sse("error", {"message": f"{type(e).__name__}: {short(e, 200)}"})

        return StreamingResponse(events(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    @app.get("/threads/{thread_id}")
    async def get_thread(thread_id: str, customer_id: str = Depends(customer)) -> dict:
        if owner_of(thread_id) != customer_id:
            raise HTTPException(404, "Thread not found.")
        return await thread_view(thread_id, customer_id)

    # ---- admin ---------------------------------------------------------------------
    def refund_row(r: dict) -> dict:
        order = app.state.store.get_order(r["order_id"])
        cust = app.state.store.get_customer(order["customer_id"])
        return {**r, "customer": {"id": cust["id"], "name": cust["name"], "tier": cust["tier"]},
                "order": {"total": order["total"], "status": order["status"],
                          "delivered_at": order["delivered_at"], "items": order["items"]}}

    @app.get("/admin/refunds")
    async def admin_refunds(status: str | None = None, _: str = Depends(admin)) -> list[dict]:
        if status and status not in ("pending", "approved", "rejected", "executed"):
            raise HTTPException(422, "status must be pending, approved, rejected or executed.")
        return [refund_row(r) for r in reversed(app.state.store.list_refunds(status))]

    @app.post("/admin/refunds/{request_id}/decision")
    async def admin_decision(request_id: str, body: Decision, who: str = Depends(admin)) -> dict:
        try:
            result = app.state.store.decide_refund(request_id, body.approve, who)
        except StoreError as e:
            app.state.store.record_audit(who, "refund_decision", request_id, "error", str(e))
            raise HTTPException(409 if "already" in str(e) else 404, str(e)) from None
        app.state.store.record_audit(who, "refund_decision", request_id,
                                     "approved" if body.approve else "rejected")
        rows = app.state.db.run(
            "SELECT thread_id, customer_id FROM api_pending WHERE request_id = ?", (request_id,))
        if rows:  # let the paused conversation continue in the background
            t = asyncio.create_task(_resume(app, rows[0]["thread_id"], rows[0]["customer_id"]))
            app.state.tasks.add(t)
            t.add_done_callback(app.state.tasks.discard)
        return {**result, "resuming": bool(rows)}

    @app.get("/admin/crm")
    async def admin_crm(limit: int = 50, _: str = Depends(admin)) -> list[dict]:
        return app.state.store.list_crm(max(1, min(limit, 200)))

    @app.get("/admin/audit")
    async def admin_audit(limit: int = 100, _: str = Depends(admin)) -> list[dict]:
        return app.state.store.list_audit(max(1, min(limit, 500)))

    @app.middleware("http")
    async def access_log(request: Request, call_next):
        rid = uuid.uuid4().hex[:12]
        t0 = time.perf_counter()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            response.headers["X-Request-Id"] = rid
            return response
        finally:  # SSE responses are logged when the stream starts
            log.info("request", extra={
                "request_id": rid, "method": request.method, "path": request.url.path,
                "status": status, "ms": round((time.perf_counter() - t0) * 1000)})

    return app


async def _resume(app: FastAPI, thread_id: str, customer_id: str) -> None:
    try:
        await app.state.graph.ainvoke(
            Command(resume=True),
            {"configurable": {"thread_id": thread_id, "customer_id": customer_id},
             "recursion_limit": 12})
    except Exception:
        log.exception("resuming thread %s failed", thread_id)


def main() -> None:
    import argparse

    import uvicorn

    ap = argparse.ArgumentParser(description="Northwind support agent API")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--with-mcp", action="store_true",
                    help="also start the two MCP servers (local development)")
    args = ap.parse_args()
    setup_logging(os.environ.get("LOG_LEVEL", "INFO"))
    if not config.database_url():
        raise SystemExit("Set DATABASE_URL to the Postgres database (docker compose up -d).")

    def serve() -> None:
        server = uvicorn.Server(uvicorn.Config(create_app(), host=args.host, port=args.port, log_config=None))
        if sys.platform == "win32":  # psycopg's async driver needs the selector loop
            asyncio.run(server.serve(), loop_factory=asyncio.SelectorEventLoop)
        else:
            asyncio.run(server.serve())

    if args.with_mcp:
        from .runtime import mcp_servers

        with mcp_servers():
            serve()
    else:
        serve()


if __name__ == "__main__":
    main()
