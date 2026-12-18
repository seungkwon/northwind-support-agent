"use client";

import { ChevronDown } from "lucide-react";
import type { Customer } from "@/lib/api";

export function CustomerPicker({ customers, value, onChange }: { customers: Customer[]; value: string; onChange: (id: string) => void }) {
  return (
    <label className="relative flex min-w-0 items-center">
      <span className="sr-only">Signed-in customer</span>
      <select
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className="h-9 w-full min-w-0 max-w-[11rem] appearance-none truncate rounded-lg border border-line bg-surface pl-3 pr-8 text-sm font-medium sm:max-w-none outline-none transition hover:border-brand/50 focus-visible:outline-2 focus-visible:outline-brand"
      >
        {customers.map((c) => (
          <option key={c.id} value={c.id}>
            {c.name} {c.tier === "vip" ? "★ VIP" : ""} · {c.id}
          </option>
        ))}
      </select>
      <ChevronDown className="pointer-events-none absolute right-2.5 size-4 text-muted" />
    </label>
  );
}
