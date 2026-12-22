"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import { BarChart3, Download, Eye, RefreshCw, Sparkles } from "lucide-react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useState } from "react";

import {
  QualityFlagsBadges,
  RankDeltaBadge,
  RunStatusBadge,
  UncertaintyBadge,
} from "@/components/Badges";
import { api } from "@/lib/api";
import { formatPc, formatUtc } from "@/lib/formatters";

export default function ConjunctionExplorerPage() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const runId = params.id;

  const [uncertaintyFilter, setUncertaintyFilter] = useState("");
  const [staleOnly, setStaleOnly] = useState(false);
  const [sortBy, setSortBy] = useState("priority_rank");

  const runQuery = useQuery({
    queryKey: ["run", runId],
    queryFn: () => api.getRun(runId),
    refetchInterval: (query) => {
      const st = query.state.data?.status;
      return st === "QUEUED" || st === "RUNNING" ? 1500 : false;
    },
  });

  const eventsQuery = useQuery({
    queryKey: ["run-events", runId, uncertaintyFilter, staleOnly, sortBy],
    queryFn: () =>
      api.listRunEvents(runId, {
        uncertainty_mode: uncertaintyFilter || undefined,
        stale_only: staleOnly,
        sort_by: sortBy,
        limit: 200,
      }),
    enabled: runQuery.data?.status === "COMPLETED",
  });

  const replayMutation = useMutation({
    mutationFn: () => api.replayRun(runId),
    onSuccess: (res) => {
      router.push(`/runs/${res.run_id}`);
    },
  });

  const briefMutation = useMutation({
    mutationFn: () => api.generateRunBrief(runId),
  });

  const run = runQuery.data;
  const events = eventsQuery.data?.items || [];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <div className="flex items-center gap-3">
            <h1 className="text-2xl font-semibold text-white tracking-tight">
              Conjunction Explorer
            </h1>
            {run && <RunStatusBadge status={run.status} />}
          </div>
          <p className="text-xs font-mono text-slate-400 mt-1">
            Run {runId} • Source: {run?.source_name || "—"} • Threshold: {run?.threshold_km ?? "—"} km
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Link
            href={`/runs/${runId}/benchmarks`}
            className="px-3 py-1.5 rounded-lg bg-panel border border-slate-700 hover:bg-panelHover text-xs font-medium text-sky-300 flex items-center gap-1.5"
          >
            <BarChart3 className="h-3.5 w-3.5" />
            Benchmark Studio
          </Link>
          <button
            type="button"
            onClick={() => briefMutation.mutate()}
            disabled={briefMutation.isPending || run?.status !== "COMPLETED"}
            className="px-3 py-1.5 rounded-lg bg-indigo-500/20 border border-indigo-400/40 hover:bg-indigo-500/30 disabled:opacity-50 text-xs font-medium text-indigo-200 flex items-center gap-1.5"
          >
            <Sparkles className="h-3.5 w-3.5" />
            {briefMutation.isPending ? "Generating Brief..." : "AI Shift Brief"}
          </button>
          <button
            type="button"
            onClick={() => replayMutation.mutate()}
            disabled={replayMutation.isPending}
            className="px-3 py-1.5 rounded-lg bg-panel border border-slate-700 hover:bg-panelHover text-xs font-medium text-slate-200 flex items-center gap-1.5"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            Deterministic Replay
          </button>
          <a
            href={api.exportUrl(runId, "csv")}
            className="px-3 py-1.5 rounded-lg bg-panel border border-slate-700 hover:bg-panelHover text-xs font-medium text-slate-200 flex items-center gap-1.5"
          >
            <Download className="h-3.5 w-3.5" />
            CSV
          </a>
          <a
            href={api.exportUrl(runId, "json")}
            className="px-3 py-1.5 rounded-lg bg-panel border border-slate-700 hover:bg-panelHover text-xs font-medium text-slate-200 flex items-center gap-1.5"
          >
            <Download className="h-3.5 w-3.5" />
            JSON
          </a>
        </div>
      </div>

      {/* Run Telemetry Strip */}
      {run && (
        <div className="grid grid-cols-2 sm:grid-cols-5 gap-3">
          <div className="bg-panel border border-slate-800 rounded-lg p-3">
            <div className="text-[11px] text-slate-400">Objects Screened</div>
            <div className="text-lg font-mono font-bold text-white">{run.object_count}</div>
          </div>
          <div className="bg-panel border border-slate-800 rounded-lg p-3">
            <div className="text-[11px] text-slate-400">Conjunction Events</div>
            <div className="text-lg font-mono font-bold text-sky-300">{run.event_count}</div>
          </div>
          <div className="bg-panel border border-slate-800 rounded-lg p-3">
            <div className="text-[11px] text-slate-400">Uncertainty Coverage</div>
            <div className="text-lg font-mono font-bold text-emerald-300">
              {(run.uncertainty_mode_coverage * 100).toFixed(0)}%
            </div>
          </div>
          <div className="bg-panel border border-slate-800 rounded-lg p-3">
            <div className="text-[11px] text-slate-400">PROXY_ONLY / COV</div>
            <div className="text-lg font-mono font-bold text-amber-300">
              {run.proxy_only_count} / {run.covariance_available_count}
            </div>
          </div>
          <div className="bg-panel border border-slate-800 rounded-lg p-3">
            <div className="text-[11px] text-slate-400">Runtime</div>
            <div className="text-lg font-mono font-bold text-white">
              {run.runtime_ms ? `${run.runtime_ms.toFixed(0)} ms` : run.stage}
            </div>
          </div>
        </div>
      )}

      {/* Gemini AI Shift Handoff Brief */}
      {(briefMutation.data || briefMutation.isError) && (
        <div className="bg-indigo-950/30 border border-indigo-500/40 rounded-xl p-4 space-y-2">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2 text-xs font-semibold text-indigo-200">
              <Sparkles className="h-4 w-4 text-indigo-400" />
              Gemini Analyst Triage Brief ({briefMutation.data?.model || "AI Copilot"})
            </div>
            <span className="text-[11px] font-mono text-indigo-300/80">
              Grounded in deterministic run telemetry
            </span>
          </div>
          {briefMutation.isError ? (
            <p className="text-xs text-rose-400">{(briefMutation.error as Error).message}</p>
          ) : (
            <p className="text-sm text-slate-100 whitespace-pre-line leading-relaxed">
              {briefMutation.data?.brief}
            </p>
          )}
        </div>
      )}

      {/* Filter Bar */}
      <div className="bg-panel border border-slate-800 rounded-xl p-3 flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-3">
          <select
            value={uncertaintyFilter}
            onChange={(e) => setUncertaintyFilter(e.target.value)}
            className="bg-slate-950 border border-slate-800 rounded-lg px-2.5 py-1.5 text-xs text-slate-200"
          >
            <option value="">All Uncertainty Modes</option>
            <option value="PROXY_ONLY">PROXY_ONLY</option>
            <option value="COVARIANCE_AVAILABLE">COVARIANCE_AVAILABLE</option>
          </select>

          <select
            value={sortBy}
            onChange={(e) => setSortBy(e.target.value)}
            className="bg-slate-950 border border-slate-800 rounded-lg px-2.5 py-1.5 text-xs text-slate-200"
          >
            <option value="priority_rank">Sort: OrbitalGuard Priority</option>
            <option value="miss_distance">Sort: Miss Distance (Ascending)</option>
            <option value="tca_utc">Sort: TCA (Chronological)</option>
          </select>

          <label className="flex items-center gap-1.5 text-xs text-slate-300 cursor-pointer">
            <input
              type="checkbox"
              checked={staleOnly}
              onChange={(e) => setStaleOnly(e.target.checked)}
              className="accent-amber-400"
            />
            Stale TLEs only
          </label>
        </div>

        <span className="text-xs font-mono text-slate-400">
          Showing {events.length} of {eventsQuery.data?.total ?? 0} events
        </span>
      </div>

      {/* Events Table */}
      <div className="bg-panel border border-slate-800 rounded-xl overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-xs">
            <thead>
              <tr className="text-left text-slate-400 border-b border-slate-800 bg-slate-950/40">
                <th className="px-3 py-2.5">Rank</th>
                <th className="px-3 py-2.5">vs Dist</th>
                <th className="px-3 py-2.5">Conjunction Pair</th>
                <th className="px-3 py-2.5">TCA (UTC)</th>
                <th className="px-3 py-2.5 text-right">Miss (km)</th>
                <th className="px-3 py-2.5 text-right">Rel Vel</th>
                <th className="px-3 py-2.5 text-right">Age (h)</th>
                <th className="px-3 py-2.5">Uncertainty</th>
                <th className="px-3 py-2.5 text-right">Score</th>
                <th className="px-3 py-2.5 text-right">Inspect</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70">
              {events.map((ev) => (
                <tr key={ev.id} className="hover:bg-panelHover/60">
                  <td className="px-3 py-2.5 font-mono font-bold text-white">
                    #{ev.priority_rank}
                  </td>
                  <td className="px-3 py-2.5">
                    <RankDeltaBadge
                      proposedRank={ev.priority_rank}
                      baselineRank={ev.baseline_ranks.distance_only}
                    />
                  </td>
                  <td className="px-3 py-2.5">
                    <div className="font-medium text-slate-100">
                      {ev.object_a_name}{" "}
                      <span className="text-slate-400 font-mono">({ev.object_a_norad_id})</span> vs{" "}
                      {ev.object_b_name}{" "}
                      <span className="text-slate-400 font-mono">({ev.object_b_norad_id})</span>
                    </div>
                    <div className="mt-1">
                      <QualityFlagsBadges flags={ev.quality_flags} />
                    </div>
                  </td>
                  <td className="px-3 py-2.5 font-mono text-slate-300">
                    {formatUtc(ev.tca_utc)}
                  </td>
                  <td className="px-3 py-2.5 text-right font-mono text-sky-300 font-semibold">
                    {ev.miss_distance_km.toFixed(3)}
                  </td>
                  <td className="px-3 py-2.5 text-right font-mono text-slate-300">
                    {ev.relative_velocity_km_s.toFixed(2)} km/s
                  </td>
                  <td className="px-3 py-2.5 text-right font-mono text-slate-300">
                    {ev.max_element_age_hours.toFixed(1)}h
                  </td>
                  <td className="px-3 py-2.5">
                    <UncertaintyBadge mode={ev.uncertainty_mode} />
                    <div className="text-[10px] font-mono text-slate-400 mt-0.5">
                      Pc: {formatPc(ev.formal_pc, ev.uncertainty_mode)}
                    </div>
                  </td>
                  <td className="px-3 py-2.5 text-right font-mono font-bold text-emerald-300">
                    {ev.priority_score.toFixed(1)}
                  </td>
                  <td className="px-3 py-2.5 text-right">
                    <Link
                      href={`/events/${ev.id}`}
                      className="inline-flex items-center gap-1 px-2.5 py-1 rounded bg-sky-500/15 text-sky-300 border border-sky-500/30 hover:bg-sky-500/25"
                    >
                      <Eye className="h-3 w-3" />
                      3D
                    </Link>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
