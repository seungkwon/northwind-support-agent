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

## Planned stack

Python MCP SDK, LangGraph, FastAPI, Next.js + Tailwind, Postgres + pgvector (Supabase), Docker Compose.

## Roadmap

- [ ] MCP server with seed data (SQLite), runnable over stdio and Streamable HTTP
- [ ] RAG + LangGraph agent with human approval
- [ ] FastAPI chat/approval API and a minimal chat UI
- [ ] Auth, retries, structured and audit logging
- [ ] Prompt-injection and failure-mode tests with an evaluation table
- [ ] Docker Compose and cloud deployment

## License

TBD
