"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { Moon, ShieldCheck, Sun } from "lucide-react";
import { useSyncExternalStore } from "react";
import { cn } from "./ui";

function subscribeTheme(onChange: () => void) {
  const observer = new MutationObserver(onChange);
  observer.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
  return () => observer.disconnect();
}

export function ThemeToggle() {
  // The theme lives on <html data-theme>, set before first paint by the inline script.
  const theme = useSyncExternalStore(
    subscribeTheme,
    () => (document.documentElement.dataset.theme === "dark" ? "dark" : "light"),
    () => "light",
  );
  const flip = () => {
    const next = theme === "dark" ? "light" : "dark";
    document.documentElement.dataset.theme = next;
    try {
      localStorage.setItem("nw-theme", next);
    } catch {
      /* storage can be disabled */
    }
  };
  return (
    <button
      onClick={flip}
      aria-label={theme === "dark" ? "Switch to light theme" : "Switch to dark theme"}
      className="grid size-9 place-items-center rounded-lg border border-line bg-surface text-muted transition hover:text-ink focus-visible:outline-2 focus-visible:outline-brand"
    >
      {theme === "dark" ? <Sun className="size-4" /> : <Moon className="size-4" />}
    </button>
  );
}

export function Header({ children }: { children?: React.ReactNode }) {
  const path = usePathname();
  const tab = (href: string, label: string) => (
    <Link
      href={href}
      className={cn(
        "rounded-lg px-2.5 py-1.5 text-sm font-medium transition sm:px-3",
        path === href ? "bg-brand-soft text-brand" : "text-muted hover:text-ink",
      )}
    >
      {label}
    </Link>
  );
  return (
    <header className="sticky top-0 z-20 border-b border-line bg-bg/80 backdrop-blur">
      <div className="mx-auto flex h-16 w-full max-w-[1280px] items-center gap-2 px-3 sm:gap-4 sm:px-4">
        <Link href="/" className="flex items-center gap-2.5">
          <span className="grid size-9 place-items-center rounded-xl bg-gradient-to-br from-brand to-[#7c3aed] text-sm font-bold text-white shadow-card">
            N
          </span>
          <span className="hidden leading-tight sm:block">
            <span className="block text-sm font-semibold">Northwind Support</span>
            <span className="hidden text-xs text-muted sm:block">AI agent · demo with synthetic data</span>
          </span>
        </Link>
        <nav className="flex items-center gap-0.5 sm:ml-2 sm:gap-1">
          {tab("/", "Customer")}
          {tab("/admin", "Admin")}
        </nav>
        <div className="ml-auto flex min-w-0 items-center gap-2">
          <span className="hidden items-center gap-1.5 text-xs text-muted md:flex">
            <ShieldCheck className="size-3.5" /> Refunds need human approval
          </span>
          {children}
          <ThemeToggle />
        </div>
      </div>
    </header>
  );
}
