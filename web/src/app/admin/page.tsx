"use client";

import { Inbox, KeyRound, LogOut } from "lucide-react";
import { useState } from "react";
import { ApprovalCard } from "@/components/ApprovalCard";
import { Header } from "@/components/Header";
import { Card, Pill, money } from "@/components/ui";
import { useAdmin } from "@/lib/use-admin";

const STATUS_TONE = { pending: "tone-wait", approved: "tone-run", executed: "tone-ok", rejected: "tone-block" } as const;
type Filter = "all" | keyof typeof STATUS_TONE;

function when(iso: string) {
  return new Date(iso).toLocaleString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
}

function SignIn({ error, onSubmit }: { error: string | null; onSubmit: (t: string) => void }) {
  const [value, setValue] = useState("");
  return (
    <div className="mx-auto mt-16 w-full max-w-sm px-4">
      <Card className="p-6">
        <span className="grid size-10 place-items-center rounded-xl bg-brand-soft text-brand">
          <KeyRound className="size-5" />
        </span>
        <h1 className="mt-4 text-lg font-semibold">Manager console</h1>
        <p className="mt-1 text-sm text-muted">Enter the admin token to review refund requests. It is kept for this tab only.</p>
        <form
          className="mt-5 space-y-3"
          onSubmit={(e) => {
            e.preventDefault();
            if (value.trim()) onSubmit(value.trim());
          }}
        >
          <input
            type="password"
            value={value}
            onChange={(e) => setValue(e.target.value)}
            placeholder="Admin token"
            aria-label="Admin token"
            autoFocus
            className="h-10 w-full rounded-lg border border-line bg-surface-2 px-3 text-sm outline-none focus:border-brand/60"
          />
          {error && (
            <p className="text-sm text-[var(--block)]" role="alert">
              {error}
            </p>
          )}
          <button className="h-10 w-full rounded-lg bg-brand text-sm font-semibold text-white transition hover:opacity-90">Sign in</button>
        </form>
      </Card>
    </div>
  );
}

export default function AdminPage() {
  const admin = useAdmin();
  const [filter, setFilter] = useState<Filter>("all");

  if (!admin.ready) return <Header />;
  if (!admin.token)
    return (
      <>
        <Header />
        <SignIn error={admin.error} onSubmit={admin.signIn} />
      </>
    );

  const pending = admin.refunds.filter((r) => r.status === "pending");
  const counts = (s: string) => admin.refunds.filter((r) => r.status === s).length;
  const rows = admin.refunds.filter((r) => filter === "all" || r.status === filter);

  return (
    <>
      <Header>
        <button onClick={admin.signOut} className="flex h-9 items-center gap-1.5 rounded-lg border border-line bg-surface px-3 text-sm text-muted transition hover:text-ink">
          <LogOut className="size-4" /> Sign out
        </button>
      </Header>
      <main className="mx-auto w-full max-w-[1280px] flex-1 space-y-6 px-4 py-6">
        {admin.error && (
          <div className="tone-block tone-chip rounded-xl px-4 py-3 text-sm" role="alert">
            {admin.error}
          </div>
        )}

        <section className="grid grid-cols-2 gap-3 md:grid-cols-4">
          {(["pending", "approved", "executed", "rejected"] as const).map((s) => (
            <Card key={s} className={`${STATUS_TONE[s]} p-4`}>
              <p className="text-xs font-medium capitalize text-muted">{s === "executed" ? "Refunded" : s === "rejected" ? "Declined" : s}</p>
              <p className="tone-text mt-1 text-3xl font-semibold tracking-tight">{counts(s)}</p>
            </Card>
          ))}
        </section>

        <section>
          <h2 className="mb-3 flex items-center gap-2 text-sm font-semibold">
            Needs your decision {pending.length > 0 && <Pill tone="tone-wait">{pending.length}</Pill>}
          </h2>
          {pending.length === 0 ? (
            <Card className="grid place-items-center gap-2 px-6 py-12 text-center">
              <Inbox className="size-7 text-muted" />
              <p className="text-sm font-medium">Nothing waiting for approval</p>
              <p className="max-w-sm text-sm text-muted">When a customer asks for a refund and the agent files a request, it shows up here.</p>
            </Card>
          ) : (
            <div className="grid gap-4 lg:grid-cols-2">
              {pending.map((r) => (
                <ApprovalCard key={r.request_id} refund={r} busy={admin.busy === r.request_id} onDecide={(a) => admin.decide(r.request_id, a)} />
              ))}
            </div>
          )}
        </section>

        <div className="grid gap-6 lg:grid-cols-2">
          <section>
            <div className="mb-3 flex items-center justify-between">
              <h2 className="text-sm font-semibold">Refund requests</h2>
              <div className="flex gap-1">
                {(["all", "pending", "executed", "rejected"] as const).map((f) => (
                  <button
                    key={f}
                    onClick={() => setFilter(f)}
                    className={`rounded-md px-2.5 py-1 text-xs font-medium capitalize transition ${filter === f ? "bg-brand-soft text-brand" : "text-muted hover:text-ink"}`}
                  >
                    {f}
                  </button>
                ))}
              </div>
            </div>
            <Card className="overflow-hidden">
              {rows.length === 0 ? (
                <p className="px-5 py-8 text-center text-sm text-muted">No requests yet.</p>
              ) : (
                <table className="w-full text-sm">
                  <thead className="bg-surface-2 text-left text-xs text-muted">
                    <tr>
                      <th className="px-4 py-2.5 font-medium">Request</th>
                      <th className="px-4 py-2.5 font-medium">Customer</th>
                      <th className="px-4 py-2.5 text-right font-medium">Amount</th>
                      <th className="px-4 py-2.5 font-medium">Status</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-line">
                    {rows.map((r) => (
                      <tr key={r.request_id}>
                        <td className="px-4 py-2.5 font-mono text-xs">
                          {r.request_id}
                          <span className="block text-muted">{r.order_id}</span>
                        </td>
                        <td className="px-4 py-2.5">{r.customer.name}</td>
                        <td className="px-4 py-2.5 text-right font-mono text-xs">{money(r.amount)}</td>
                        <td className="px-4 py-2.5">
                          <Pill tone={STATUS_TONE[r.status]}>{r.status === "executed" ? "refunded" : r.status === "rejected" ? "declined" : r.status}</Pill>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </Card>
          </section>

          <section>
            <h2 className="mb-3 text-sm font-semibold">CRM log</h2>
            <Card className="overflow-hidden">
              {admin.crm.length === 0 ? (
                <p className="px-5 py-8 text-center text-sm text-muted">Nothing logged yet.</p>
              ) : (
                <ul className="divide-y divide-line">
                  {admin.crm.map((c) => (
                    <li key={c.id} className="px-4 py-3">
                      <div className="flex items-center justify-between gap-2">
                        <Pill tone={c.outcome === "refund_executed" ? "tone-ok" : c.outcome === "refund_declined" ? "tone-block" : "tone-muted"}>{c.outcome.replace("_", " ")}</Pill>
                        <span className="font-mono text-[11px] text-muted">
                          {c.customer_id} · {when(c.created_at)}
                        </span>
                      </div>
                      <p className="mt-1.5 text-sm leading-relaxed text-muted">{c.summary}</p>
                    </li>
                  ))}
                </ul>
              )}
            </Card>
          </section>
        </div>
      </main>
    </>
  );
}
