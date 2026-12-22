"use client";

import { useQuery } from "@tanstack/react-query";
import { Activity, ArrowRight, Bell, Database, Play, ShieldCheck } from "lucide-react";
import Link from "next/link";

import { RunStatusBadge } from "@/components/Badges";
import { api } from "@/lib/api";
import { formatRelativeAge, formatUtc } from "@/lib/formatters";

export default function MissionOverviewPage() {
  const sourcesQuery = useQuery({
    queryKey: ["sources"],
    queryFn: () => api.listSources(),
  });
  const runsQuery = useQuery({
    queryKey: ["runs"],
    queryFn: () => api.listRuns(),
  });
  const alertsQuery = useQuery({
    queryKey: ["alerts"],
    queryFn: () => api.listAlerts(),
  });

  const sources = sourcesQuery.data?.items || [];
  const runs = runsQuery.data?.items || [];
  const alerts = alertsQuery.data?.items || [];

  const latestSource = sources[0];
  const latestCompletedRun = runs.find((r) => r.status === "COMPLETED");

  return (
    <div className="space-y-6">
      {/* Header & Quick CTA */}
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold text-white tracking-tight">
            Mission Overview
          </h1>
          <p className="text-sm text-slate-400">
            Commercial conjunction screening, uncertainty separation, and observation prioritisation.
          </p>
        </div>
        <div className="flex items-center gap-2.5">
          <Link
            href="/catalog"
            className="px-3.5 py-2 rounded-lg border border-slate-700 bg-panel hover:bg-panelHover text-sm font-medium text-slate-200 flex items-center gap-2"
          >
            <Database className="h-4 w-4 text-sky-400" />
            Manage Catalog
          </Link>
          <Link
            href="/runs/new"
            className="px-4 py-2 rounded-lg bg-sky-500 hover:bg-sky-400 text-slate-950 font-semibold text-sm flex items-center gap-2 transition-colors"
          >
            <Play className="h-4 w-4" />
            New Screening Run
          </Link>
        </div>
      </div>

      {/* KPI Strip */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="bg-panel border border-slate-800 rounded-xl p-4">
          <div className="flex items-center justify-between text-slate-400 text-xs uppercase tracking-wider">
            <span>Active Catalog Size</span>
            <Database className="h-4 w-4 text-sky-400" />
          </div>
          <div className="mt-2 text-2xl font-mono font-bold text-white">
            {latestSource ? latestSource.accepted_count.toLocaleString() : "0"}
          </div>
          <div className="mt-1 text-xs text-slate-400 truncate">
            {latestSource ? latestSource.source_name : "No snapshot ingested"}
          </div>
        </div>

        <div className="bg-panel border border-slate-800 rounded-xl p-4">
          <div className="flex items-center justify-between text-slate-400 text-xs uppercase tracking-wider">
            <span>Latest Snapshot Age</span>
            <Activity className="h-4 w-4 text-emerald-400" />
          </div>
          <div className="mt-2 text-2xl font-mono font-bold text-white">
            {latestSource ? formatRelativeAge(latestSource.retrieved_at) : "—"}
          </div>
          <div className="mt-1 text-xs text-slate-400">
            {latestSource
              ? `${latestSource.stale_object_count} stale (>72h) elements`
              : "Awaiting ingestion"}
          </div>
        </div>

        <div className="bg-panel border border-slate-800 rounded-xl p-4">
          <div className="flex items-center justify-between text-slate-400 text-xs uppercase tracking-wider">
            <span>Latest Screening Queue</span>
            <ShieldCheck className="h-4 w-4 text-amber-400" />
          </div>
          <div className="mt-2 text-2xl font-mono font-bold text-white">
            {latestCompletedRun ? latestCompletedRun.event_count : "0"}
          </div>
          <div className="mt-1 text-xs text-slate-400">
            {latestCompletedRun
              ? `${latestCompletedRun.proxy_only_count} PROXY_ONLY / ${latestCompletedRun.covariance_available_count} COV`
              : "No completed runs yet"}
          </div>
        </div>

        <div className="bg-panel border border-slate-800 rounded-xl p-4">
          <div className="flex items-center justify-between text-slate-400 text-xs uppercase tracking-wider">
            <span>Watchlist Alerts</span>
            <Bell className="h-4 w-4 text-rose-400" />
          </div>
          <div className="mt-2 text-2xl font-mono font-bold text-white">
            {alerts.length}
          </div>
          <div className="mt-1 text-xs text-slate-400">
            Audited deliveries &amp; rule triggers
          </div>
        </div>
      </div>

      {/* Recent Runs & Recent Alerts */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <div className="lg:col-span-2 bg-panel border border-slate-800 rounded-xl overflow-hidden">
          <div className="px-4 py-3 border-b border-slate-800 flex items-center justify-between">
            <h2 className="text-sm font-semibold text-white">Recent Screening Runs</h2>
            <Link href="/history" className="text-xs text-sky-400 hover:text-sky-300">
              View all runs →
            </Link>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="text-left text-xs text-slate-400 border-b border-slate-800 bg-slate-950/40">
                  <th className="px-4 py-2.5">Status</th>
                  <th className="px-4 py-2.5">Source</th>
                  <th className="px-4 py-2.5">Window</th>
                  <th className="px-4 py-2.5 text-right">Events</th>
                  <th className="px-4 py-2.5 text-right">Runtime</th>
                  <th className="px-4 py-2.5 text-right">Explore</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70">
                {runs.length === 0 ? (
                  <tr>
                    <td colSpan={6} className="px-4 py-8 text-center text-slate-400 text-xs">
                      No analysis runs found. Ingest a catalog or run the demo seed script, then launch a screening run.
                    </td>
                  </tr>
                ) : (
                  runs.slice(0, 6).map((run) => (
                    <tr key={run.id} className="hover:bg-panelHover/60">
                      <td className="px-4 py-2.5">
                        <RunStatusBadge status={run.status} />
                      </td>
                      <td className="px-4 py-2.5 font-mono text-xs text-slate-200">
                        {run.source_name || run.source_id.slice(0, 8)}
                      </td>
                      <td className="px-4 py-2.5 text-xs text-slate-400 font-mono">
                        {formatUtc(run.start_time_utc)}
                      </td>
                      <td className="px-4 py-2.5 text-right font-mono text-slate-200">
                        {run.event_count}
                      </td>
                      <td className="px-4 py-2.5 text-right font-mono text-xs text-slate-400">
                        {run.runtime_ms ? `${run.runtime_ms.toFixed(0)} ms` : "—"}
                      </td>
                      <td className="px-4 py-2.5 text-right">
                        <Link
                          href={`/runs/${run.id}`}
                          className="inline-flex items-center gap-1 text-xs font-medium text-sky-400 hover:text-sky-300"
                        >
                          Open <ArrowRight className="h-3 w-3" />
                        </Link>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </div>

        <div className="bg-panel border border-slate-800 rounded-xl overflow-hidden flex flex-col">
          <div className="px-4 py-3 border-b border-slate-800 flex items-center justify-between">
            <h2 className="text-sm font-semibold text-white">Alert Feed</h2>
            <Link href="/history" className="text-xs text-sky-400 hover:text-sky-300">
              Manage rules →
            </Link>
          </div>
          <div className="divide-y divide-slate-800/70 flex-1">
            {alerts.length === 0 ? (
              <div className="p-6 text-center text-xs text-slate-400">
                No triggered alerts yet.
              </div>
            ) : (
              alerts.slice(0, 5).map((al) => (
                <Link
                  key={al.id}
                  href={`/events/${al.event_id}`}
                  className="block p-3.5 hover:bg-panelHover/60 transition-colors"
                >
                  <div className="flex items-center justify-between text-xs">
                    <span className="font-semibold text-rose-300">{al.rule_name}</span>
                    <span className="font-mono text-[11px] text-slate-400">{al.status}</span>
                  </div>
                  <div className="mt-1 text-xs font-mono text-slate-200 truncate">
                    {String(al.payload_json.pair || al.event_id)}
                  </div>
                  <div className="mt-1 text-[11px] text-slate-400 font-mono">
                    Miss: {String(al.payload_json.miss_distance_km ?? "—")} km • Score:{" "}
                    {String(al.payload_json.priority_score ?? "—")}
                  </div>
                </Link>
              ))
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
