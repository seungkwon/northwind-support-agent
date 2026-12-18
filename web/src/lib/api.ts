export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8000";

export type Citation = { source: string; clause: string };
export type Customer = { id: string; name: string; tier: "standard" | "vip" };
export type ChatMessage = { id: string; role: "user" | "assistant"; text: string; citations?: Citation[] };

export type RefundItem = { product_id: string; name: string; qty: number; unit_price: number; refundable: boolean };
export type Refund = {
  request_id: string;
  order_id: string;
  amount: number;
  reason: string;
  status: "pending" | "approved" | "rejected" | "executed";
  approved_by: string | null;
  created_at: string;
  customer: { id: string; name: string; tier: "standard" | "vip" };
  order: { total: number; status: string; delivered_at: string | null; items: RefundItem[] };
};
export type CrmEntry = { id: number; customer_id: string; summary: string; outcome: string; created_at: string };

export type StreamEvent =
  | { event: "start"; data: { thread_id: string } }
  | { event: "node"; data: { node: string; label: string } }
  | { event: "tool_start"; data: { id: string; name: string; args: Record<string, unknown> } }
  | { event: "tool_end"; data: { id: string; name: string; ok: boolean; headline: string; code: string | null } }
  | { event: "approval_required"; data: { request_id: string; order_id: string; amount: number; reason: string } }
  | { event: "message"; data: { text: string; citations: Citation[] } }
  | { event: "done"; data: { thread_id: string } }
  | { event: "error"; data: { message: string } };

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

async function failure(res: Response): Promise<ApiError> {
  let detail = res.statusText;
  try {
    const body = await res.json();
    detail = typeof body.detail === "string" ? body.detail : detail;
  } catch {
    /* keep statusText */
  }
  return new ApiError(res.status, detail);
}

export async function getJson<T>(path: string, headers: Record<string, string> = {}): Promise<T> {
  const res = await fetch(`${API_URL}${path}`, { headers, cache: "no-store" });
  if (!res.ok) throw await failure(res);
  return res.json();
}

export async function postJson<T>(path: string, body: unknown, headers: Record<string, string> = {}): Promise<T> {
  const res = await fetch(`${API_URL}${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json", ...headers },
    body: JSON.stringify(body),
  });
  if (!res.ok) throw await failure(res);
  return res.json();
}

/** POST /chat and call `onEvent` for each server-sent event as it arrives. */
export async function streamChat(
  customerId: string,
  message: string,
  threadId: string | null,
  onEvent: (e: StreamEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  const res = await fetch(`${API_URL}/chat`, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Customer-Id": customerId },
    body: JSON.stringify({ message, thread_id: threadId }),
    signal,
  });
  if (!res.ok || !res.body) throw await failure(res);
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let cut: number;
    while ((cut = buffer.indexOf("\n\n")) >= 0) {
      const block = buffer.slice(0, cut);
      buffer = buffer.slice(cut + 2);
      const event = /^event: (.+)$/m.exec(block)?.[1];
      const data = /^data: (.+)$/m.exec(block)?.[1];
      if (event && data) onEvent({ event, data: JSON.parse(data) } as StreamEvent);
    }
  }
}
