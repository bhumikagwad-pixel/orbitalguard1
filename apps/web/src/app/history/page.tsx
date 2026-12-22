"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bell, Download, Plus, RefreshCw, Shield } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { FormEvent, useState } from "react";

import { RunStatusBadge } from "@/components/Badges";
import { api } from "@/lib/api";
import { formatUtc } from "@/lib/formatters";

export default function HistoryPage() {
  const qc = useQueryClient();
  const router = useRouter();

  const runsQuery = useQuery({ queryKey: ["runs"], queryFn: () => api.listRuns() });
  const watchlistsQuery = useQuery({
    queryKey: ["watchlists"],
    queryFn: () => api.listWatchlists(),
  });
  const alertsQuery = useQuery({ queryKey: ["alerts"], queryFn: () => api.listAlerts() });

  const [wlName, setWlName] = useState("");
  const [wlNorads, setWlNorads] = useState("");

  const [ruleName, setRuleName] = useState("");
  const [ruleMinScore, setRuleMinScore] = useState(65);
  const [ruleMaxMiss, setRuleMaxMiss] = useState(5);

  const replayMutation = useMutation({
    mutationFn: (runId: string) => api.replayRun(runId),
    onSuccess: (res) => router.push(`/runs/${res.run_id}`),
  });

  const createWlMutation = useMutation({
    mutationFn: () => {
      const ids = wlNorads
        .split(/[\s,]+/)
        .map((s) => Number(s.trim()))
        .filter((n) => Number.isInteger(n) && n > 0);
      return api.createWatchlist({
        name: wlName,
        description: "Operator fleet watchlist",
        norad_ids: ids,
      });
    },
    onSuccess: () => {
      setWlName("");
      setWlNorads("");
      qc.invalidateQueries({ queryKey: ["watchlists"] });
    },
  });

  const createRuleMutation = useMutation({
    mutationFn: () =>
      api.createAlertRule({
        name: ruleName,
        min_priority_score: ruleMinScore,
        max_miss_distance_km: ruleMaxMiss,
        trigger_on_stale: true,
      }),
    onSuccess: () => {
      setRuleName("");
      qc.invalidateQueries({ queryKey: ["alerts"] });
    },
  });

  const runs = runsQuery.data?.items || [];
  const watchlists = watchlistsQuery.data?.items || [];
  const alerts = alertsQuery.data?.items || [];

  function handleWlSubmit(e: FormEvent) {
    e.preventDefault();
    if (!wlName.trim()) return;
    createWlMutation.mutate();
  }

  function handleRuleSubmit(e: FormEvent) {
    e.preventDefault();
    if (!ruleName.trim()) return;
    createRuleMutation.mutate();
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold text-white tracking-tight">
          Run History, Watchlists &amp; Alerts
        </h1>
        <p className="text-sm text-slate-400">
          Reproducible analysis archive, CSV/JSON audit exports, operator watchlists, and alert delivery history.
        </p>
      </div>

      {/* Saved Runs Archive */}
      <div className="bg-panel border border-slate-800 rounded-xl overflow-hidden">
        <div className="px-4 py-3 border-b border-slate-800">
          <h2 className="text-sm font-semibold text-white">Saved Screening Runs</h2>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-xs">
            <thead>
              <tr className="text-left text-slate-400 border-b border-slate-800 bg-slate-950/40">
                <th className="px-4 py-2">Status</th>
                <th className="px-4 py-2">Snapshot</th>
                <th className="px-4 py-2">Created (UTC)</th>
                <th className="px-4 py-2 text-right">Events</th>
                <th className="px-4 py-2 text-right">Runtime</th>
                <th className="px-4 py-2 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70 font-mono">
              {runs.map((r) => (
                <tr key={r.id} className="hover:bg-panelHover/60">
                  <td className="px-4 py-2.5">
                    <RunStatusBadge status={r.status} />
                  </td>
                  <td className="px-4 py-2.5 font-sans text-slate-100">
                    <Link href={`/runs/${r.id}`} className="hover:text-sky-300 font-medium">
                      {r.source_name || r.source_id.slice(0, 8)}
                    </Link>
                  </td>
                  <td className="px-4 py-2.5 text-slate-400">{formatUtc(r.created_at)}</td>
                  <td className="px-4 py-2.5 text-right text-sky-300">{r.event_count}</td>
                  <td className="px-4 py-2.5 text-right text-slate-300">
                    {r.runtime_ms ? `${r.runtime_ms.toFixed(0)} ms` : "—"}
                  </td>
                  <td className="px-4 py-2.5 text-right space-x-2 whitespace-nowrap">
                    <button
                      type="button"
                      onClick={() => replayMutation.mutate(r.id)}
                      className="inline-flex items-center gap-1 px-2 py-1 rounded bg-slate-800 hover:bg-slate-700 text-slate-200"
                    >
                      <RefreshCw className="h-3 w-3" />
                      Replay
                    </button>
                    <a
                      href={api.exportUrl(r.id, "csv")}
                      className="inline-flex items-center gap-1 px-2 py-1 rounded bg-slate-800 hover:bg-slate-700 text-slate-200"
                    >
                      <Download className="h-3 w-3" />
                      CSV
                    </a>
                    <a
                      href={api.exportUrl(r.id, "json")}
                      className="inline-flex items-center gap-1 px-2 py-1 rounded bg-slate-800 hover:bg-slate-700 text-slate-200"
                    >
                      <Download className="h-3 w-3" />
                      JSON
                    </a>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {/* Watchlists & Alert Rules */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="bg-panel border border-slate-800 rounded-xl p-4 space-y-4">
          <div className="flex items-center gap-2 text-sm font-semibold text-white">
            <Shield className="h-4 w-4 text-sky-400" />
            Operator Watchlists
          </div>
          <form onSubmit={handleWlSubmit} className="flex flex-wrap gap-2">
            <input
              type="text"
              placeholder="Watchlist name"
              value={wlName}
              onChange={(e) => setWlName(e.target.value)}
              className="flex-1 min-w-[140px] bg-slate-950 border border-slate-800 rounded-lg px-3 py-1.5 text-xs text-white"
            />
            <input
              type="text"
              placeholder="NORAD IDs (e.g. 25544, 100001)"
              value={wlNorads}
              onChange={(e) => setWlNorads(e.target.value)}
              className="flex-1 min-w-[180px] bg-slate-950 border border-slate-800 rounded-lg px-3 py-1.5 text-xs text-white font-mono"
            />
            <button
              type="submit"
              className="px-3 py-1.5 rounded-lg bg-sky-500 text-slate-950 font-semibold text-xs flex items-center gap-1"
            >
              <Plus className="h-3.5 w-3.5" />
              Add
            </button>
          </form>
          <div className="divide-y divide-slate-800/70 text-xs">
            {watchlists.map((w) => (
              <div key={w.id} className="py-2 flex items-center justify-between">
                <span className="font-medium text-slate-200">{w.name}</span>
                <span className="font-mono text-slate-400">
                  {w.norad_ids.join(", ") || "Empty"}
                </span>
              </div>
            ))}
          </div>
        </div>

        <div className="bg-panel border border-slate-800 rounded-xl p-4 space-y-4">
          <div className="flex items-center gap-2 text-sm font-semibold text-white">
            <Bell className="h-4 w-4 text-rose-400" />
            Alert Rules &amp; Recent Deliveries
          </div>
          <form onSubmit={handleRuleSubmit} className="grid grid-cols-1 sm:grid-cols-4 gap-2">
            <input
              type="text"
              placeholder="Rule name"
              value={ruleName}
              onChange={(e) => setRuleName(e.target.value)}
              className="sm:col-span-2 bg-slate-950 border border-slate-800 rounded-lg px-3 py-1.5 text-xs text-white"
            />
            <input
              type="number"
              value={ruleMinScore}
              onChange={(e) => setRuleMinScore(Number(e.target.value))}
              placeholder="Min Score"
              className="bg-slate-950 border border-slate-800 rounded-lg px-2 py-1.5 text-xs text-white font-mono"
            />
            <button
              type="submit"
              className="px-3 py-1.5 rounded-lg bg-rose-500 text-slate-950 font-semibold text-xs"
            >
              Add Rule
            </button>
          </form>

          <div className="max-h-52 overflow-y-auto divide-y divide-slate-800/70 text-xs font-mono">
            {alerts.map((al) => (
              <div key={al.id} className="py-2 flex items-center justify-between gap-2">
                <div className="truncate">
                  <span className="text-rose-300 font-sans font-semibold">{al.rule_name}:</span>{" "}
                  <Link href={`/events/${al.event_id}`} className="text-slate-200 hover:underline">
                    {String(al.payload_json.pair || al.event_id)}
                  </Link>
                </div>
                <span className="text-slate-400 shrink-0">{al.status}</span>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
