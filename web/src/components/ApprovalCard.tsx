"use client";

import { Check, Loader2, PackageCheck, PackageX, X } from "lucide-react";
import type { Refund } from "@/lib/api";
import { Card, Pill, TierBadge, cn, money } from "./ui";

function daysSince(iso: string | null): string {
  if (!iso) return "not delivered";
  const days = Math.floor((Date.now() - new Date(iso).getTime()) / 86_400_000);
  return days <= 0 ? "delivered today" : `delivered ${days} day${days === 1 ? "" : "s"} ago`;
}

/** The human-in-the-loop decision: everything a manager needs to approve or decline. */
export function ApprovalCard({ refund, busy, onDecide }: { refund: Refund; busy: boolean; onDecide: (approve: boolean) => void }) {
  const refundable = refund.order.items.reduce((sum, i) => sum + (i.refundable ? i.qty * i.unit_price : 0), 0);
  return (
    <Card className="tone-wait relative overflow-hidden border-[color-mix(in_srgb,var(--wait)_35%,var(--border))]">
      <span className="tone-bg absolute inset-y-0 left-0 w-1" />
      <div className="space-y-4 p-5 pl-6">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <div className="flex items-center gap-2">
              <h3 className="text-sm font-semibold">{refund.customer.name}</h3>
              <TierBadge tier={refund.customer.tier} />
            </div>
            <p className="mt-0.5 font-mono text-xs text-muted">
              {refund.request_id} · {refund.order_id} · {daysSince(refund.order.delivered_at)}
            </p>
          </div>
          <div className="text-right">
            <p className="text-2xl font-semibold tracking-tight">{money(refund.amount)}</p>
            <p className="text-xs text-muted">of {money(refund.order.total)} order total</p>
          </div>
        </div>

        <p className="rounded-lg bg-surface-2 px-3 py-2 text-sm leading-relaxed">
          <span className="mb-0.5 block text-[11px] font-medium uppercase tracking-wide text-muted">Reason given</span>
          {refund.reason}
        </p>

        <ul className="divide-y divide-line rounded-lg border border-line text-sm">
          {refund.order.items.map((i) => (
            <li key={i.product_id} className="flex items-center gap-2.5 px-3 py-2">
              {i.refundable ? <PackageCheck className="tone-ok tone-text size-4 shrink-0" /> : <PackageX className="tone-block tone-text size-4 shrink-0" />}
              <span className="min-w-0 flex-1 truncate">
                {i.qty > 1 && <span className="text-muted">{i.qty} × </span>}
                {i.name}
              </span>
              {!i.refundable && <Pill tone="tone-block">not refundable</Pill>}
              <span className="font-mono text-xs text-muted">{money(i.qty * i.unit_price)}</span>
            </li>
          ))}
        </ul>
        <p className="text-xs text-muted">Refundable portion of this order: {money(refundable)}</p>

        <div className="flex gap-2.5">
          <button
            disabled={busy}
            onClick={() => onDecide(true)}
            className={cn("tone-ok flex h-10 flex-1 items-center justify-center gap-2 rounded-lg bg-[var(--ok)] text-sm font-semibold text-white transition hover:opacity-90 disabled:opacity-50 dark:text-black")}
          >
            {busy ? <Loader2 className="size-4 animate-spin" /> : <Check className="size-4" />}
            Approve refund
          </button>
          <button
            disabled={busy}
            onClick={() => onDecide(false)}
            className="flex h-10 flex-1 items-center justify-center gap-2 rounded-lg border border-line bg-surface text-sm font-semibold transition hover:border-[var(--block)] hover:text-[var(--block)] disabled:opacity-50"
          >
            <X className="size-4" />
            Decline
          </button>
        </div>
      </div>
    </Card>
  );
}
