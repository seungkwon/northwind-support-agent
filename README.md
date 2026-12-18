# Northwind Support Agent

A customer-support AI agent for **Northwind Goods**, a fictional online shop. All brands, customers and orders are synthetic.

The agent answers order and policy questions, and handles refund requests with a **human approval step**. Data is read and written only through a separate **MCP server**, so permissions are enforced server-side rather than trusted to the model.

> **Status:** in development. This README will be filled in as each part lands.

## Design highlights

- **Standalone MCP server** (tools, resources, prompts) with per-token permission tiers: read / write / sensitive.
- **LangGraph agent** with an `interrupt` before any refund is executed.
- **Approval is not an MCP tool.** It is only possible through an admin-only HTTP endpoint, so the LLM has no way to approve its own refund.
- **RAG over policy documents** with source citations.
- **Prompt-injection resilience** by limiting what the agent can do, not only by filtering text.

## Quick start

Requires Python 3.11+ and [uv](https://docs.astral.sh/uv/).

```bash
uv sync
uv run northwind-seed                      # creates northwind.db with synthetic data
uv run pytest                              # 22 tests
uv run northwind-mcp                       # stdio (default)
uv run northwind-mcp --transport streamable-http --port 8001   # http://127.0.0.1:8001/mcp
```

### MCP surface

| Tool | Tier | Notes |
| --- | --- | --- |
| `get_order` | read | Unknown orders return an explicit error |
| `search_customers` | read | Max 5 results, each with the 5 latest orders |
| `search_policies` | read | Top 3 passages with source and clause, wrapped as reference material |
| `create_refund_request` | write | Creates a *pending* request. Amount is capped by the refundable part of the order; one request per order; delivered orders only |
| `log_to_crm` | write | Summary limited to 500 characters |
| `draft_email` | write | Draft only, nothing is sent |
| `execute_refund` | sensitive | Only works after a human approved the request |

Resources: `policy://{name}`, `catalog://products`. Prompts: `apology_reply`, `refund_notice`, `polite_decline`.

The server grants the tier set in `NORTHWIND_TIER` (default `read`). Calls above that tier are refused by the server, not by the model. Token-based tiers arrive with the auth work.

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

Try: "What is the status of order NW-1001?" or "What is the refund window?"

## Planned stack

Python MCP SDK, LangGraph, FastAPI, Next.js + Tailwind, Postgres + pgvector (Supabase), Docker Compose.

## Roadmap

- [x] MCP server with seed data (SQLite), runnable over stdio and Streamable HTTP
- [ ] RAG + LangGraph agent with human approval
- [ ] FastAPI chat/approval API and a minimal chat UI
- [ ] Auth, retries, structured and audit logging
- [ ] Prompt-injection and failure-mode tests with an evaluation table
- [ ] Docker Compose and cloud deployment

## License

TBD
