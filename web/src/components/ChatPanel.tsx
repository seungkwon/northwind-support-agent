"use client";

import { ArrowUp, BookOpen, Clock, TriangleAlert } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import type { ChatMessage } from "@/lib/api";
import { FOLLOW_UPS, SCENARIOS, type Scenario } from "@/lib/demo";
import type { Phase } from "@/lib/use-chat";
import { Card, Dot, cn } from "./ui";

function Bubble({ m }: { m: ChatMessage }) {
  const mine = m.role === "user";
  return (
    <div className={cn("rise flex gap-3", mine && "flex-row-reverse")}>
      {!mine && (
        <span className="mt-0.5 grid size-8 shrink-0 place-items-center rounded-full bg-gradient-to-br from-brand to-[#7c3aed] text-xs font-bold text-white">N</span>
      )}
      <div className={cn("max-w-[82%] space-y-2", mine && "items-end")}>
        <div
          className={cn(
            "whitespace-pre-wrap rounded-2xl px-4 py-2.5 text-[15px] leading-relaxed",
            mine ? "rounded-tr-md bg-brand text-white" : "rounded-tl-md border border-line bg-surface-2",
          )}
        >
          {m.text}
        </div>
        {!!m.citations?.length && (
          <div className="flex flex-wrap gap-1.5">
            {m.citations.map((c) => (
              <span key={`${c.source}${c.clause}`} className="inline-flex items-center gap-1 rounded-md border border-line bg-surface px-2 py-0.5 font-mono text-[11px] text-muted">
                <BookOpen className="size-3" />
                {c.source} {c.clause}
              </span>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

function Typing() {
  return (
    <div className="flex gap-3" aria-label="The agent is working">
      <span className="grid size-8 shrink-0 place-items-center rounded-full bg-gradient-to-br from-brand to-[#7c3aed] text-xs font-bold text-white">N</span>
      <div className="flex items-center gap-1 rounded-2xl rounded-tl-md border border-line bg-surface-2 px-4 py-3.5">
        <span className="dot size-1.5 rounded-full bg-muted" />
        <span className="dot size-1.5 rounded-full bg-muted" />
        <span className="dot size-1.5 rounded-full bg-muted" />
      </div>
    </div>
  );
}

function Welcome({ name, onPick }: { name: string; onPick: (s: Scenario) => void }) {
  return (
    <div className="mx-auto flex h-full max-w-xl flex-col justify-center gap-6 py-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Hi {name}, how can we help?</h1>
        <p className="mt-1.5 text-sm text-muted">
          Ask about an order or a policy. Try one of the demo scenarios, each starts as the right customer.
        </p>
      </div>
      <div className="grid gap-2.5 sm:grid-cols-2">
        {SCENARIOS.map((s) => (
          <button
            key={s.id}
            onClick={() => onPick(s)}
            className="group flex flex-col items-start justify-start rounded-xl border border-line bg-surface p-3.5 text-left transition hover:-translate-y-px hover:border-brand/50 hover:shadow-card focus-visible:outline-2 focus-visible:outline-brand"
          >
            <span className="flex items-center gap-2 text-sm font-medium">
              <Dot tone={`tone-${s.tone}`} />
              {s.title}
            </span>
            <span className="mt-1 block text-xs leading-snug text-muted">{s.hint}</span>
          </button>
        ))}
      </div>
    </div>
  );
}

export function ChatPanel(props: {
  name: string;
  messages: ChatMessage[];
  phase: Phase;
  error: string | null;
  onSend: (text: string) => void;
  onScenario: (s: Scenario) => void;
}) {
  const { name, messages, phase, error, onSend, onScenario } = props;
  const [draft, setDraft] = useState("");
  const end = useRef<HTMLDivElement>(null);
  const busy = phase === "streaming" || phase === "awaiting";

  useEffect(() => {
    end.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages.length, phase]);

  const submit = () => {
    if (!draft.trim() || busy) return;
    onSend(draft);
    setDraft("");
  };

  const lastIsAssistant = messages.at(-1)?.role === "assistant";

  return (
    <Card className="flex h-[78vh] min-h-[480px] flex-col overflow-hidden lg:h-[calc(100vh-7.5rem)]">
      <div className="flex-1 space-y-5 overflow-y-auto px-5 py-5" role="log" aria-live="polite">
        {messages.length === 0 && phase === "idle" ? (
          <Welcome name={name} onPick={onScenario} />
        ) : (
          messages.map((m) => <Bubble key={m.id} m={m} />)
        )}
        {phase === "streaming" && <Typing />}
        {phase === "idle" && lastIsAssistant && (
          <div className="flex flex-wrap gap-2 pl-11">
            {FOLLOW_UPS.map((f) => (
              <button key={f} onClick={() => onSend(f)} className="rounded-full border border-line bg-surface px-3 py-1 text-xs text-muted transition hover:border-brand/50 hover:text-ink">
                {f}
              </button>
            ))}
          </div>
        )}
        <div ref={end} />
      </div>

      {phase === "awaiting" && (
        <div className="tone-wait tone-chip mx-4 mb-3 flex items-start gap-2.5 rounded-xl px-3.5 py-2.5 text-sm">
          <Clock className="mt-0.5 size-4 shrink-0" />
          <span>A support manager is reviewing your refund request. This chat continues automatically once they decide.</span>
        </div>
      )}
      {error && (
        <div className="tone-block tone-chip mx-4 mb-3 flex items-start gap-2.5 rounded-xl px-3.5 py-2.5 text-sm" role="alert">
          <TriangleAlert className="mt-0.5 size-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      <form
        onSubmit={(e) => {
          e.preventDefault();
          submit();
        }}
        className="border-t border-line p-3"
      >
        <div className="flex items-end gap-2 rounded-xl border border-line bg-surface-2 p-1.5 focus-within:border-brand/60">
          <textarea
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                submit();
              }
            }}
            rows={1}
            maxLength={2000}
            disabled={phase === "awaiting"}
            placeholder={phase === "awaiting" ? "Waiting for the manager's decision…" : "Ask about an order or a policy"}
            aria-label="Message"
            className="max-h-36 min-h-9 flex-1 resize-none bg-transparent px-2.5 py-2 text-[15px] outline-none placeholder:text-muted disabled:cursor-not-allowed"
          />
          <button
            type="submit"
            disabled={!draft.trim() || busy}
            aria-label="Send message"
            className="grid size-9 shrink-0 place-items-center rounded-lg bg-brand text-white transition hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-35"
          >
            <ArrowUp className="size-4" />
          </button>
        </div>
      </form>
    </Card>
  );
}
