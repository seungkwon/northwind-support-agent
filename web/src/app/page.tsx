"use client";

import { useEffect, useState } from "react";
import { ChatPanel } from "@/components/ChatPanel";
import { CustomerPicker } from "@/components/CustomerPicker";
import { Header } from "@/components/Header";
import { Timeline } from "@/components/Timeline";
import { type Customer, getJson } from "@/lib/api";
import type { Scenario } from "@/lib/demo";
import { useChat } from "@/lib/use-chat";

export default function CustomerPage() {
  const [customers, setCustomers] = useState<Customer[]>([]);
  const [offline, setOffline] = useState(false);
  const chat = useChat("C003");

  useEffect(() => {
    getJson<Customer[]>("/demo/customers")
      .then(setCustomers)
      .catch(() => setOffline(true));
  }, []);

  const current = customers.find((c) => c.id === chat.customerId);
  const first = current?.name.split(" ")[0] ?? "there";
  const onScenario = (s: Scenario) => chat.send(s.message, s.customer);

  return (
    <>
      <Header>
        {customers.length > 0 && (
          <CustomerPicker customers={customers} value={chat.customerId} onChange={(id) => chat.reset(id)} />
        )}
      </Header>
      <main className="mx-auto grid w-full max-w-[1280px] flex-1 gap-5 px-4 py-5 lg:grid-cols-[minmax(0,1fr)_390px]">
        {offline && (
          <div className="tone-block tone-chip rounded-xl px-4 py-3 text-sm lg:col-span-2" role="alert">
            Can&apos;t reach the agent API. Start it with <code className="font-mono">northwind-api --with-mcp</code> and reload.
          </div>
        )}
        <ChatPanel
          name={first}
          messages={chat.messages}
          phase={chat.phase}
          error={chat.error}
          onSend={(t) => chat.send(t)}
          onScenario={onScenario}
        />
        <Timeline steps={chat.steps} phase={chat.phase} />
      </main>
    </>
  );
}
