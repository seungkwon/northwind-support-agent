"use client";

import { BookOpenText, CheckCircle2, FilePlus2, Loader2, PackageSearch, ShieldAlert, ShieldCheck, UserCheck, UserSearch, XCircle } from "lucide-react";
import type { Phase, Step } from "@/lib/use-chat";
import { Card, Pill, TONE, cn } from "./ui";

function icon(step: Step) {
  const cls = "size-4";
  if (step.status === "running") return <Loader2 className={cn(cls, "animate-spin")} />;
  if (step.status === "blocked") return <ShieldAlert className={cls} />;
  if (step.status === "error") return <XCircle className={cls} />;
  if (step.kind === "approval") return <UserCheck className={cls} />;
  switch (step.title) {
    case "Look up order":
      return <PackageSearch className={cls} />;
    case "Search store policies":
      return <BookOpenText className={cls} />;
    case "Find customer":
      return <UserSearch className={cls} />;
    case "Create refund request":
      return <FilePlus2 className={cls} />;
    default:
      return <CheckCircle2 className={cls} />;
  }
}

const PHASE: Record<Phase, { label: string; tone: string }> = {
  idle: { label: "Idle", tone: "tone-muted" },
  streaming: { label: "Working", tone: "tone-run" },
  awaiting: { label: "Waiting for manager", tone: "tone-wait" },
  error: { label: "Error", tone: "tone-block" },
};

export function Timeline({ steps, phase }: { steps: Step[]; phase: Phase }) {
  const p = PHASE[phase];
  return (
    <Card className="flex h-full min-h-[320px] flex-col overflow-hidden">
      <div className="flex items-center justify-between border-b border-line px-5 py-4">
        <div>
          <h2 className="text-sm font-semibold">Agent activity</h2>
          <p className="text-xs text-muted">What the agent does, step by step</p>
        </div>
        <Pill tone={p.tone}>{p.label}</Pill>
      </div>

      <ol className="flex-1 overflow-y-auto px-5 py-4" aria-live="polite">
        {steps.length === 0 && (
          <li className="grid h-full min-h-40 place-items-center text-center text-sm text-muted">
            <span>
              Tool calls, policy checks and approvals
              <br />
              appear here as they happen.
            </span>
          </li>
        )}
        {steps.map((s, i) => (
          <li key={s.id} className="rise relative flex gap-3 pb-5 last:pb-0">
            {i < steps.length - 1 && <span className="absolute left-[15px] top-8 h-[calc(100%-2rem)] w-px bg-line" />}
            <span
              className={cn(
                "tone-chip relative z-10 grid size-8 shrink-0 place-items-center rounded-full",
                TONE[s.status],
                s.status === "waiting" && "pulse-ring",
              )}
            >
              {icon(s)}
            </span>
            <div className="min-w-0 flex-1 pt-0.5">
              <div className="flex items-baseline justify-between gap-2">
                <p className="text-sm font-medium">{s.title}</p>
                {s.ms !== undefined && <span className="font-mono text-[11px] text-muted">{s.ms} ms</span>}
              </div>
              {s.detail && <p className="mt-0.5 truncate font-mono text-xs text-muted">{s.detail}</p>}
              {s.result && (
                <p className={cn("mt-1.5 rounded-lg px-2.5 py-1.5 text-xs leading-relaxed", TONE[s.status], s.status === "blocked" || s.status === "waiting" ? "tone-chip" : "bg-surface-2 text-muted")}>
                  {s.code && <span className="mr-1.5 rounded bg-black/5 px-1 py-px font-mono text-[10px] uppercase dark:bg-white/10">{s.code}</span>}
                  {s.result}
                </p>
              )}
            </div>
          </li>
        ))}
      </ol>

      <div className="flex items-start gap-2 border-t border-line bg-surface-2 px-5 py-3 text-xs text-muted">
        <ShieldCheck className="mt-px size-3.5 shrink-0 tone-ok tone-text" />
        <span>The agent can only request a refund. Approval comes from a manager, and the refund tool is not available to the model.</span>
      </div>
    </Card>
  );
}
