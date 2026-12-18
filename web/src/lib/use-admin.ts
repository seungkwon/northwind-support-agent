"use client";

import { useCallback, useEffect, useState, useSyncExternalStore } from "react";
import { ApiError, type CrmEntry, type Refund, getJson, postJson } from "./api";

const KEY = "nw-admin-token";

// sessionStorage as an external store, so the token is read without setState-in-effect.
const listeners = new Set<() => void>();
const subscribe = (cb: () => void) => {
  listeners.add(cb);
  return () => void listeners.delete(cb);
};
const readToken = () => sessionStorage.getItem(KEY);
function writeToken(token: string | null) {
  if (token) sessionStorage.setItem(KEY, token);
  else sessionStorage.removeItem(KEY);
  listeners.forEach((l) => l());
}

/** Admin session: the token lives in sessionStorage only, so closing the tab signs out. */
export function useAdmin() {
  const token = useSyncExternalStore(subscribe, readToken, () => null);
  const ready = useSyncExternalStore(subscribe, () => true, () => false);
  const [refunds, setRefunds] = useState<Refund[]>([]);
  const [crm, setCrm] = useState<CrmEntry[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  const auth = useCallback((t: string) => ({ Authorization: `Bearer ${t}` }), []);

  const refresh = useCallback(async () => {
    if (!token) return;
    try {
      const [r, c] = await Promise.all([
        getJson<Refund[]>("/admin/refunds", auth(token)),
        getJson<CrmEntry[]>("/admin/crm?limit=30", auth(token)),
      ]);
      setRefunds(r);
      setCrm(c);
      setError(null);
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) {
        writeToken(null);
        setError("That admin token was not accepted.");
      } else {
        setError(e instanceof ApiError ? e.message : "Could not reach the agent API.");
      }
    }
  }, [token, auth]);

  useEffect(() => {
    if (!token) return;
    const first = setTimeout(refresh, 0);
    const timer = setInterval(refresh, 3000);
    return () => {
      clearTimeout(first);
      clearInterval(timer);
    };
  }, [token, refresh]);

  const signIn = async (candidate: string) => {
    setError(null);
    try {
      await getJson("/admin/refunds", auth(candidate));
      writeToken(candidate);
    } catch (e) {
      setError(e instanceof ApiError && e.status === 401 ? "That admin token was not accepted." : e instanceof ApiError ? e.message : "Could not reach the agent API.");
    }
  };

  const signOut = () => {
    writeToken(null);
    setRefunds([]);
    setCrm([]);
  };

  const decide = async (requestId: string, approve: boolean) => {
    if (!token) return;
    setBusy(requestId);
    try {
      await postJson(`/admin/refunds/${requestId}/decision`, { approve }, auth(token));
      await refresh();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not record the decision.");
    } finally {
      setBusy(null);
    }
  };

  return { ready, token, refunds, crm, error, busy, signIn, signOut, decide };
}
