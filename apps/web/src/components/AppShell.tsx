"use client";

import { AlertTriangle, Database, History, Orbit, Play, ShieldAlert } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { ReactNode } from "react";

import { AuthBannerButton } from "@/components/AuthBannerButton";
import { ADVISORY_NOTICE } from "@/lib/types";

const NAV_ITEMS = [
  { href: "/", label: "Overview", icon: Orbit },
  { href: "/catalog", label: "Catalog", icon: Database },
  { href: "/runs/new", label: "New Run", icon: Play },
  { href: "/history", label: "History & Alerts", icon: History },
];

export function AppShell({ children }: { children: ReactNode }) {
  const pathname = usePathname();

  return (
    <div className="min-h-screen bg-obsidian text-slate-100 flex flex-col">
      {/* Persistent Advisory Research & Triage Mode Banner */}
      <div className="bg-amber-950/60 border-b border-amber-500/30 px-4 py-1.5 text-xs text-amber-200 flex items-center justify-center gap-2">
        <AlertTriangle className="h-3.5 w-3.5 text-amber-400 shrink-0" />
        <span className="font-semibold tracking-wide uppercase">
          Advisory Research &amp; Triage Mode:
        </span>
        <span className="text-amber-100/90">{ADVISORY_NOTICE}</span>
      </div>

      {/* Mission Control Top Navigation */}
      <header className="border-b border-slate-800/90 bg-panel/90 backdrop-blur sticky top-0 z-30">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 h-14 flex items-center justify-between gap-4">
          <Link href="/" className="flex items-center gap-2.5 group">
            <div className="h-8 w-8 rounded-lg bg-sky-500/15 border border-sky-400/40 flex items-center justify-center">
              <ShieldAlert className="h-4 w-4 text-sky-400 group-hover:text-sky-300" />
            </div>
            <div>
              <span className="font-semibold tracking-tight text-white">OrbitalGuard</span>
              <span className="ml-2 text-[11px] font-mono px-1.5 py-0.5 rounded bg-slate-800 text-sky-300 border border-slate-700">
                SSA v0.1
              </span>
            </div>
          </Link>

          <nav className="flex items-center gap-1 overflow-x-auto">
            {NAV_ITEMS.map(({ href, label, icon: Icon }) => {
              const active =
                href === "/" ? pathname === "/" : pathname?.startsWith(href);
              return (
                <Link
                  key={href}
                  href={href}
                  className={`flex items-center gap-1.5 px-3 py-1.5 rounded-md text-sm font-medium transition-colors whitespace-nowrap ${
                    active
                      ? "bg-sky-500/15 text-sky-300 border border-sky-500/40"
                      : "text-slate-300 hover:text-white hover:bg-slate-800/70"
                  }`}
                >
                  <Icon className="h-4 w-4" />
                  {label}
                </Link>
              );
            })}
            <div className="pl-2 ml-1 border-l border-slate-800">
              <AuthBannerButton />
            </div>
          </nav>
        </div>
      </header>

      <main className="flex-1 max-w-7xl w-full mx-auto px-4 sm:px-6 py-6">
        {children}
      </main>
    </div>
  );
}
