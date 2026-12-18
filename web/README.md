# Northwind Support — web UI

Next.js (App Router) + Tailwind CSS. It talks only to the agent API (`../src/northwind/api.py`).

- `/` customer chat with a live **agent activity** timeline (tool calls, policy checks, refusals, approval wait)
- `/admin` manager console: approval cards, refund requests, CRM log (admin token required)

```bash
npm install
npm run dev        # http://localhost:3000
```

The API URL defaults to `http://127.0.0.1:8000`. Override it with `NEXT_PUBLIC_API_URL`.
The admin token is entered in the browser and kept in `sessionStorage` for that tab only.
