"""Wires the agent to two MCP servers over HTTP and a Postgres checkpointer.

HTTP (not stdio) because the Postgres async driver needs the selector event loop on Windows,
and because this is the same shape as the deployed system: MCP server as a separate service.
"""
from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from collections.abc import AsyncIterator, Iterator
from contextlib import AsyncExitStack, asynccontextmanager, contextmanager
from dataclasses import dataclass
from pathlib import Path

from . import auth, config
from .agent import build_graph

ROOT = Path(__file__).resolve().parents[2]
AGENT_PORT, EXEC_PORT = 8101, 8102


def _wait(port: int, timeout: float = 30) -> None:
    end = time.time() + timeout
    while time.time() < end:
        with socket.socket() as s:
            s.settimeout(0.3)
            if s.connect_ex(("127.0.0.1", port)) == 0:
                return
        time.sleep(0.3)
    raise RuntimeError(f"MCP server on port {port} did not start")


@contextmanager
def mcp_servers() -> Iterator[None]:
    """Start the two MCP servers (write tier for the model, sensitive tier for execution)."""
    procs = []
    auth.ensure_tokens()  # random per-run secrets unless the environment provides them
    try:
        for tier, port in (("write", AGENT_PORT), ("sensitive", EXEC_PORT)):
            env = {**os.environ, "NORTHWIND_TIER": tier, "PYTHONPATH": str(ROOT / "src")}
            procs.append(subprocess.Popen(
                [sys.executable, "-m", "northwind.server", "--transport", "streamable-http",
                 "--port", str(port)], env=env, cwd=ROOT,
                stdout=subprocess.DEVNULL))  # stderr: structured logs
        for port in (AGENT_PORT, EXEC_PORT):
            _wait(port)
        yield
    finally:
        for p in procs:
            p.terminate()
        for p in procs:
            try:
                p.wait(timeout=10)
            except subprocess.TimeoutExpired:
                p.kill()


@dataclass
class Runtime:
    graph: object


@asynccontextmanager
async def open_runtime() -> AsyncIterator[Runtime]:
    from langchain_mcp_adapters.client import MultiServerMCPClient
    from langchain_mcp_adapters.tools import load_mcp_tools

    tokens = auth.configured_tokens()
    # The model-facing connection holds the write token; only the execute node holds the
    # sensitive one. Each server also caps what its token can do (NORTHWIND_TIER).
    cfg = {name: {"transport": "streamable_http", "url": f"http://127.0.0.1:{port}/mcp",
                  "headers": {"Authorization": f"Bearer {tokens[tier]}"}}
           for name, port, tier in (("agent", AGENT_PORT, "write"),
                                    ("exec", EXEC_PORT, "sensitive"))}
    client = MultiServerMCPClient(cfg)
    async with AsyncExitStack() as stack:
        sessions = {n: await stack.enter_async_context(client.session(n)) for n in cfg}
        tools = {n: {t.name: t for t in await load_mcp_tools(s)} for n, s in sessions.items()}
        url = config.database_url()
        if url:
            from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

            saver = await stack.enter_async_context(AsyncPostgresSaver.from_conn_string(url))
            await saver.setup()
        else:
            from langgraph.checkpoint.memory import MemorySaver

            saver = MemorySaver()
        yield Runtime(build_graph(config.make_llm(), tools["agent"], tools["exec"], saver))
