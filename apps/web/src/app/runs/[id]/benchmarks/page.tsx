"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import { ArrowLeft, Sliders } from "lucide-react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useState } from "react";
import {
  CartesianGrid,
  ResponsiveContainer,
  Scatter,
  ScatterChart,
  Tooltip,
  XAxis,
  YAxis,
  ZAxis,
} from "recharts";

import { UncertaintyBadge } from "@/components/Badges";
import { api } from "@/lib/api";
import type { PrioritisationWeights } from "@/lib/types";

export default function BenchmarksPage() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const runId = params.id;

  const benchQuery = useQuery({
    queryKey: ["run-benchmarks", runId],
    queryFn: () => api.getRunBenchmarks(runId),
  });

  const [showClone, setShowClone] = useState(false);
  const [weights, setWeights] = useState<PrioritisationWeights>({
    miss_distance: 30,
    relative_velocity: 15,
    element_age: 20,
    propagation_horizon: 10,
    covariance_missing: 10,
    asset_criticality: 15,
  });

  const replayMutation = useMutation({
    mutationFn: () => {
      const sum = Object.values(weights).reduce((a, b) => a + b, 0) || 1;
      return api.replayRun(runId, {
        miss_distance: weights.miss_distance / sum,
        relative_velocity: weights.relative_velocity / sum,
        element_age: weights.element_age / sum,
        propagation_horizon: weights.propagation_horizon / sum,
        covariance_missing: weights.covariance_missing / sum,
        asset_criticality: weights.asset_criticality / sum,
      });
    },
    onSuccess: (res) => router.push(`/runs/${res.run_id}/benchmarks`),
  });

  const data = benchQuery.data;
  const benchmarks = data?.benchmarks || [];
  const shifts = data?.rank_shifts || [];

  const scatterData = shifts.map((s) => ({
    x: s.distance_only_rank,
    y: s.proposed_rank,
    pair: s.pair,
    score: Number(s.priority_score.toFixed(1)),
  }));

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <Link
            href={`/runs/${runId}`}
            className="inline-flex items-center gap-1.5 text-xs text-sky-400 hover:text-sky-300 mb-2"
          >
            <ArrowLeft className="h-3.5 w-3.5" />
            Back to Conjunction Explorer
          </Link>
          <h1 className="text-2xl font-semibold text-white tracking-tight">
            Benchmark Studio
          </h1>
          <p className="text-sm text-slate-400">
            Controlled 3-way evaluation on identical conjunction candidates: Distance-Only vs Rule-Based vs OrbitalGuard.
          </p>
        </div>

        <button
          type="button"
          onClick={() => setShowClone((v) => !v)}
          className="px-3.5 py-2 rounded-lg bg-sky-500 hover:bg-sky-400 text-slate-950 font-semibold text-xs flex items-center gap-1.5"
        >
          <Sliders className="h-3.5 w-3.5" />
          Clone &amp; Adjust Weights
        </button>
      </div>

      {showClone && (
        <div className="bg-panel border border-sky-500/40 rounded-xl p-4 space-y-4">
          <div className="text-sm font-semibold text-white">
            Sensitivity Replay (Same Snapshot &amp; Geometry, Adjusted Weights)
          </div>
          <div className="grid grid-cols-2 md:grid-cols-3 gap-4">
            {(Object.keys(weights) as Array<keyof PrioritisationWeights>).map((k) => (
              <div key={k} className="space-y-1">
                <div className="flex justify-between text-xs font-mono text-slate-300">
                  <span>{k}</span>
                  <span>{weights[k]}</span>
                </div>
                <input
                  type="range"
                  min={0}
                  max={100}
                  value={weights[k]}
                  onChange={(e) =>
                    setWeights((prev) => ({ ...prev, [k]: Number(e.target.value) }))
                  }
                  className="w-full accent-sky-400"
                />
              </div>
            ))}
          </div>
          <div className="flex justify-end">
            <button
              type="button"
              onClick={() => replayMutation.mutate()}
              disabled={replayMutation.isPending}
              className="px-4 py-2 rounded-lg bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-semibold text-xs"
            >
              {replayMutation.isPending ? "Replaying..." : "Run Sensitivity Replay"}
            </button>
          </div>
        </div>
      )}

      {/* Spearman & Top-k Metric Cards */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        {benchmarks.map((b) => (
          <div key={b.baseline_name} className="bg-panel border border-slate-800 rounded-xl p-4 space-y-2">
            <div className="text-xs font-mono uppercase tracking-wider text-sky-300">
              {b.baseline_name}
            </div>
            <div className="flex items-baseline justify-between">
              <span className="text-xs text-slate-400">Spearman ρ vs Proposed</span>
              <span className="text-xl font-mono font-bold text-white">
                {b.spearman_vs_proposed !== null && b.spearman_vs_proposed !== undefined
                  ? b.spearman_vs_proposed.toFixed(3)
                  : "—"}
              </span>
            </div>
            <div className="text-xs font-mono text-slate-300 space-y-1 pt-1 border-t border-slate-800/80">
              <div className="flex justify-between">
                <span className="text-slate-400">Top-5 Overlap:</span>
                <span>{b.top_k_overlap["5"] ?? 0} / 5</span>
              </div>
              <div className="flex justify-between">
                <span className="text-slate-400">Top-5 Stale Promoted:</span>
                <span className="text-amber-300">{b.top_k_stale_promoted["5"] ?? 0}</span>
              </div>
              <div className="flex justify-between">
                <span className="text-slate-400">Top-10 High-Unc Promoted:</span>
                <span className="text-emerald-300">
                  {b.top_k_high_uncertainty_promoted["10"] ?? 0}
                </span>
              </div>
            </div>
          </div>
        ))}
      </div>

      {/* Rank-Shift Scatter Plot */}
      <div className="bg-panel border border-slate-800 rounded-xl p-4">
        <h2 className="text-sm font-semibold text-white mb-1">
          Rank Shift: Distance-Only vs OrbitalGuard Priority
        </h2>
        <p className="text-xs text-slate-400 mb-3">
          Points below the diagonal are events promoted higher by OrbitalGuard due to stale-TLE urgency, speed, or watchlist priority.
        </p>
        <div className="h-64 w-full">
          <ResponsiveContainer width="100%" height="100%">
            <ScatterChart margin={{ top: 10, right: 20, bottom: 15, left: 0 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
              <XAxis
                type="number"
                dataKey="x"
                name="Distance-Only Rank"
                stroke="#94a3b8"
                tick={{ fontSize: 11 }}
              />
              <YAxis
                type="number"
                dataKey="y"
                name="OrbitalGuard Rank"
                stroke="#94a3b8"
                tick={{ fontSize: 11 }}
              />
              <ZAxis type="number" dataKey="score" range={[50, 200]} />
              <Tooltip
                cursor={{ strokeDasharray: "3 3" }}
                contentStyle={{
                  backgroundColor: "#0f172a",
                  borderColor: "#334155",
                  fontSize: "12px",
                }}
              />
              <Scatter name="Conjunction Events" data={scatterData} fill="#38bdf8" />
            </ScatterChart>
          </ResponsiveContainer>
        </div>
      </div>

      {/* Side-by-Side Comparison Table */}
      <div className="bg-panel border border-slate-800 rounded-xl overflow-hidden">
        <div className="px-4 py-3 border-b border-slate-800">
          <h2 className="text-sm font-semibold text-white">Side-by-Side Rank Comparison</h2>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-xs">
            <thead>
              <tr className="text-left text-slate-400 border-b border-slate-800 bg-slate-950/40">
                <th className="px-4 py-2">Pair</th>
                <th className="px-4 py-2 text-right">Miss (km)</th>
                <th className="px-4 py-2">Mode</th>
                <th className="px-4 py-2 text-right">Dist Rank</th>
                <th className="px-4 py-2 text-right">Rule Rank</th>
                <th className="px-4 py-2 text-right">OrbitalGuard</th>
                <th className="px-4 py-2 text-right">Rank Shift</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70 font-mono">
              {shifts.map((row) => (
                <tr key={row.event_id} className="hover:bg-panelHover/60">
                  <td className="px-4 py-2 font-sans text-slate-100">
                    <Link href={`/events/${row.event_id}`} className="hover:text-sky-300">
                      {row.pair}
                    </Link>
                  </td>
                  <td className="px-4 py-2 text-right text-sky-300">
                    {row.miss_distance_km.toFixed(3)}
                  </td>
                  <td className="px-4 py-2">
                    <UncertaintyBadge mode={row.uncertainty_mode} />
                  </td>
                  <td className="px-4 py-2 text-right text-slate-300">#{row.distance_only_rank}</td>
                  <td className="px-4 py-2 text-right text-slate-300">#{row.rule_based_rank}</td>
                  <td className="px-4 py-2 text-right font-bold text-white">
                    #{row.proposed_rank}
                  </td>
                  <td className="px-4 py-2 text-right">
                    <span
                      className={
                        row.delta_vs_distance > 0
                          ? "text-emerald-300 font-bold"
                          : row.delta_vs_distance < 0
                          ? "text-rose-300"
                          : "text-slate-400"
                      }
                    >
                      {row.delta_vs_distance > 0
                        ? `+${row.delta_vs_distance}`
                        : row.delta_vs_distance}
                    </span>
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
