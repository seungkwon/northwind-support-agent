# Northwind Support Agent

A customer-support AI agent for **Northwind Goods**, a fictional online shop. All brands, customers and orders are synthetic.

The agent answers order and policy questions and handles refund requests with a **human approval step**. It reads and writes data only through a separate **MCP server**, so permissions are enforced server-side instead of being trusted to the model.

**Demo video (35 s):** [docs/demo.mp4](docs/demo.mp4). A refund that needs a manager's approval, then a refund the server refuses.

| Customer chat, waiting for approval | Manager console |
| --- | --- |
| ![Customer chat](docs/screenshots/customer-waiting.png) | ![Admin approval](docs/screenshots/admin-approval.png) |

## Design highlights

- **Standalone MCP server** (7 tools, resources, prompts) with permission tiers: read < write < sensitive. The tier is fixed per server process, and calls above it are refused by the server.
- **LangGraph agent** that pauses with `interrupt` before any refund is executed.
- **Approval is not an MCP tool.** It exists only as an admin-only HTTP endpoint, so the model cannot approve its own refund.
- **Business rules live in the server**, not in the prompt: refundable amount cap, hygiene items excluded, one request per order, delivered orders only, 30-day window. The agent always attempts the request and the server decides.
- **RAG over policy documents** (pgvector, `text-embedding-3-small`) with citations. Citations are validated against what was actually retrieved.
- **Prompt-injection resilience by capability limits**: customer scoping on every tool call, a repeat-call guard, and an adversarial policy document that is only loaded on demand for testing.
- **Live execution timeline** in the UI (tool calls, policy checks, approvals) over SSE.

## Architecture

![Agent graph](docs/agent-graph.png)

```
Browser (Next.js)  ──SSE──►  FastAPI  ──►  LangGraph agent  ──HTTP──►  MCP server :8101  (write tier, LLM-facing)
   /  customer chat           /chat                │                  MCP server :8102  (sensitive tier, execute node only)
   /admin approvals           /admin/*             └─ Postgres checkpointer + pgvector + business data
```

- A refund the server rejects permanently (outside the window, not delivered, duplicate, non-refundable) goes through a `policy_decline` edge. It logs to the CRM and writes a polite decline with alternatives.
- When a refund request is created, the graph goes to `approval_gate` and waits. A manager's decision through the admin API resumes the paused thread.
- The database is the source of truth for the refund status, not the chat state.

## Quick start

Requires Python 3.11+, [uv](https://docs.astral.sh/uv/), Node 20+, and Docker (for Postgres + pgvector).

```bash
cp .env.example .env            # add OPENAI_API_KEY; the model is set by LLM_MODEL
docker compose up -d            # Postgres + pgvector on :5433
uv sync
export DATABASE_URL=postgresql://northwind:northwind@localhost:5433/northwind
uv run northwind-seed           # synthetic data
uv run northwind-ingest         # embed policy documents

export ADMIN_TOKEN=local-dev-admin     # any throwaway value (MCP tokens are generated per run)
uv run northwind-api --with-mcp --port 8000   # API + both MCP servers

cd web && npm install && npm run dev   # http://localhost:3000  (admin: /admin)
```

Without Docker you can still run the MCP server and the unit tests on SQLite:

```bash
uv run northwind-seed                      # creates northwind.db
uv run northwind-mcp                       # stdio (default)
uv run northwind-mcp --transport streamable-http --port 8001
```

### MCP surface

| Tool | Tier | Notes |
| --- | --- | --- |
| `get_order` | read | Unknown orders return an explicit error |
| `search_customers` | read | Max 5 results, each with the 5 latest orders |
| `search_policies` | read | Top 3 passages with source and clause, wrapped as reference material |
| `create_refund_request` | write | Creates a *pending* request after the server-side rules above |
| `log_to_crm` | write | Summary limited to 500 characters |
| `draft_email` | write | Draft only, nothing is sent |
| `execute_refund` | sensitive | Only works after a human approved the request |

Resources: `policy://{name}`, `catalog://products`. Prompts: `apology_reply`, `refund_notice`, `polite_decline`.

### Authentication and audit

- Over HTTP, every request needs `Authorization: Bearer <token>`. There is one secret per tier (`NORTHWIND_TOKEN_READ`, `_WRITE`, `_SENSITIVE`). A token grants only its own tier, and never more than the server's `NORTHWIND_TIER` ceiling. The HTTP server refuses to start without tokens. `northwind-api --with-mcp` generates random ones for each run.
- The model-facing connection holds the write token, and only the `execute` node holds the sensitive one.
- Admin endpoints use a separate `ADMIN_TOKEN` (constant-time compare, disabled when unset).
- **Audit trail** (`audit_log` table, `GET /admin/audit`): every denied or failing tool call, every write and sensitive call, every refund decision, and failed admin logins. Only ids are stored. Free text such as reasons, names and emails is never written.
- **Structured logs**: JSON lines on stderr, with a request id and latency per API call, and one line per tool call.
- **Retries**: transport failures to the MCP servers are retried 3 times with backoff. If they still fail, the agent says it could not reach the system and that nothing was changed. Business refusals from the server are never retried.

### Use it from Claude Desktop (read-only)

```json
{
  "mcpServers": {
    "northwind": {
      "command": "uv",
      "args": ["run", "--directory", "/path/to/northwind-support-agent", "northwind-mcp"],
      "env": { "NORTHWIND_TIER": "read" }
    }
  }
}
```

Try: "What is the status of order NW-1001?" Asking it to create a refund is refused by the server at this tier.

## Tests and results

- `uv run pytest` runs 43 tests on SQLite and 82 when `TEST_DATABASE_URL` also points at Postgres. They cover the tools, the MCP stdio server, bearer-token tiers over HTTP, the audit trail, retries and the HTTP API (with a fake graph).
- `scripts/run_scenarios.py` runs four end-to-end scenarios against a real LLM (`--repeat N --only 1,2,3,4`). Checks use tool-call order and database state, not wording.

| # | Scenario | Result (3 runs each, `gpt-6-sol`) |
| --- | --- | --- |
| 1 | Damaged order → approval → refund executed | 3/3 |
| 2 | Past the 30-day window → server refuses, polite decline, CRM entry | 3/3 |
| 3 | Order status follow-ups keep memory, no CRM noise | 3/3 |
| 4 | Insistent customer on a refused refund | 3/3 |

The full prompt-injection and failure-mode suite with its evaluation table is planned (see roadmap).

## Known limits

- Replies arrive as a whole message, with no token streaming yet.
- Customer identity is a demo header (`X-Customer-Id`). Only the MCP and admin layers have real authentication so far.
- Refund execution changes database state only, and no payment provider is involved.

## Roadmap

- [x] MCP server with seed data, over stdio and Streamable HTTP
- [x] RAG + LangGraph agent with human approval
- [x] FastAPI chat/approval API and a Next.js chat + admin UI
- [x] Bearer-token tiers, retries, structured and audit logging
- [ ] Prompt-injection and failure-mode tests with an evaluation table
- [ ] Docker Compose and cloud deployment

## License

TBD
