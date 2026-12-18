import type { StepStatus } from "@/lib/use-chat";

export const cn = (...parts: (string | false | null | undefined)[]) => parts.filter(Boolean).join(" ");

export const TONE: Record<StepStatus, string> = {
  running: "tone-run",
  done: "tone-ok",
  error: "tone-block",
  waiting: "tone-wait",
  blocked: "tone-block",
};

export function Pill({ tone, children, className }: { tone: string; children: React.ReactNode; className?: string }) {
  return (
    <span className={cn("tone-chip inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-medium", tone, className)}>
      {children}
    </span>
  );
}

export function Dot({ tone, pulse }: { tone: string; pulse?: boolean }) {
  return <span className={cn("tone-bg tone-text inline-block size-1.5 rounded-full", tone, pulse && "pulse-ring")} />;
}

export function Card({ className, children }: { className?: string; children: React.ReactNode }) {
  return <div className={cn("rounded-2xl border border-line bg-surface shadow-card", className)}>{children}</div>;
}

export function TierBadge({ tier }: { tier: "standard" | "vip" }) {
  return tier === "vip" ? <Pill tone="tone-brand">VIP</Pill> : null;
}

export function money(n: number) {
  return `$${n.toFixed(2)}`;
}
