"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, type ChatMessage, type Refund, getJson, streamChat, type StreamEvent } from "./api";

export type StepStatus = "running" | "done" | "error" | "waiting" | "blocked";
export type Step = {
  id: string;
  kind: "stage" | "tool" | "approval";
  title: string;
  detail?: string;
  result?: string;
  status: StepStatus;
  ms?: number;
  code?: string | null;
};
export type Phase = "idle" | "streaming" | "awaiting" | "error";

type ThreadView = {
  thread_id: string;
  status: "idle" | "awaiting_approval";
  messages: { role: "user" | "assistant"; text: string; citations?: { source: string; clause: string }[] }[];
  refund: Pick<Refund, "request_id" | "status" | "amount" | "order_id"> | null;
};

const STAGES: Record<string, { done: string; status?: StepStatus }> = {
  classify: { done: "Understood the request" },
  policy_decline: { done: "Request refused for good, logged to CRM", status: "blocked" },
  execute: { done: "Refund executed, CRM logged, email drafted" },
  manager_declined: { done: "Manager declined, alternatives prepared" },
};

export function toolTitle(name: string, args: Record<string, unknown>): { title: string; detail?: string } {
  const a = (k: string) => (args[k] === undefined ? undefined : String(args[k]));
  switch (name) {
    case "get_order":
      return { title: "Look up order", detail: a("order_id") };
    case "search_policies":
      return { title: "Search store policies", detail: a("query") };
    case "search_customers":
      return { title: "Find customer", detail: a("email") ?? a("name") };
    case "create_refund_request":
      return { title: "Create refund request", detail: `${a("order_id")} · $${Number(args.amount ?? 0).toFixed(2)}` };
    default:
      return { title: name };
  }
}

export function useChat(initialCustomer: string) {
  const [customerId, setCustomerId] = useState(initialCustomer);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [steps, setSteps] = useState<Step[]>([]);
  const [phase, setPhase] = useState<Phase>("idle");
  const [threadId, setThreadId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const abort = useRef<AbortController | null>(null);
  const started = useRef(new Map<string, number>());

  const patch = useCallback((id: string, change: Partial<Step>) => {
    setSteps((all) => all.map((s) => (s.id === id ? { ...s, ...change } : s)));
  }, []);
  const add = useCallback((step: Step) => setSteps((all) => [...all, step]), []);

  const reset = useCallback((nextCustomer?: string) => {
    abort.current?.abort();
    setMessages([]);
    setSteps([]);
    setThreadId(null);
    setError(null);
    setPhase("idle");
    if (nextCustomer) setCustomerId(nextCustomer);
  }, []);

  const handle = useCallback(
    (e: StreamEvent) => {
      switch (e.event) {
        case "start":
          setThreadId(e.data.thread_id);
          break;
        case "node": {
          const stage = STAGES[e.data.node];
          if (stage) add({ id: `n-${e.data.node}-${started.current.size}`, kind: "stage", title: stage.done, status: stage.status ?? "done" });
          break;
        }
        case "tool_start": {
          started.current.set(e.data.id, performance.now());
          const { title, detail } = toolTitle(e.data.name, e.data.args);
          add({ id: e.data.id, kind: "tool", title, detail, status: "running" });
          break;
        }
        case "tool_end": {
          const t0 = started.current.get(e.data.id);
          patch(e.data.id, {
            status: e.data.ok ? "done" : e.data.code ? "blocked" : "error",
            result: e.data.headline,
            code: e.data.code,
            ms: t0 === undefined ? undefined : Math.round(performance.now() - t0),
          });
          break;
        }
        case "approval_required":
          add({
            id: `approval-${e.data.request_id}`,
            kind: "approval",
            title: "Waiting for a manager's decision",
            detail: `${e.data.request_id} · ${e.data.order_id} · $${e.data.amount.toFixed(2)}`,
            result: e.data.reason,
            status: "waiting",
          });
          setPhase("awaiting");
          break;
        case "message":
          setMessages((m) => [...m, { id: crypto.randomUUID(), role: "assistant", text: e.data.text, citations: e.data.citations }]);
          break;
        case "error":
          setError(e.data.message);
          setPhase("error");
          break;
        case "done":
          setPhase((p) => (p === "awaiting" ? p : "idle"));
          break;
      }
    },
    [add, patch],
  );

  const send = useCallback(
    async (text: string, as?: string) => {
      const who = as ?? customerId;
      if (as && as !== customerId) {
        abort.current?.abort();
        setMessages([]);
        setThreadId(null);
        setCustomerId(as);
      }
      const clean = text.trim();
      if (!clean) return;
      const continuing = !(as && as !== customerId);
      setError(null);
      setSteps([]);
      setPhase("streaming");
      setMessages((m) => [...(continuing ? m : []), { id: crypto.randomUUID(), role: "user", text: clean }]);
      const ctl = new AbortController();
      abort.current = ctl;
      try {
        await streamChat(who, clean, continuing ? threadId : null, handle, ctl.signal);
      } catch (err) {
        if ((err as Error).name === "AbortError") return;
        setError(err instanceof ApiError ? err.message : "Could not reach the agent API.");
        setPhase("error");
      }
    },
    [customerId, threadId, handle],
  );

  // While a refund waits for a manager, poll the thread until the conversation continues.
  useEffect(() => {
    if (phase !== "awaiting" || !threadId) return;
    let stop = false;
    const tick = async () => {
      try {
        const view = await getJson<ThreadView>(`/threads/${threadId}`, { "X-Customer-Id": customerId });
        if (stop || view.status !== "idle") return;
        setMessages(view.messages.map((m, i) => ({ id: `t-${i}`, role: m.role, text: m.text, citations: m.citations })));
        const verdict = view.refund?.status;
        setSteps((all) => {
          const rest = all.map((s) => (s.kind === "approval" ? { ...s, status: "done" as const, title: "Manager decided" } : s));
          if (verdict === "rejected") return [...rest, { id: "after", kind: "stage", title: "Manager declined, alternatives prepared", status: "blocked" }];
          return [...rest, { id: "after", kind: "stage", title: "Manager approved, refund executed, CRM logged", status: "done" }];
        });
        setPhase("idle");
      } catch {
        /* keep polling; transient errors are fine */
      }
    };
    const timer = setInterval(tick, 2000);
    return () => {
      stop = true;
      clearInterval(timer);
    };
  }, [phase, threadId, customerId]);

  useEffect(() => () => abort.current?.abort(), []);

  return { customerId, messages, steps, phase, threadId, error, send, reset };
}
