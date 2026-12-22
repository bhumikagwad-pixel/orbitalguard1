"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import { CheckCircle2, Play, Sliders } from "lucide-react";
import { useRouter } from "next/navigation";
import { FormEvent, useEffect, useMemo, useState } from "react";

import { api, subscribeRunStream, type RunProgressFrame } from "@/lib/api";
import type { PrioritisationWeights } from "@/lib/types";

const STAGES = [
  "QUEUED",
  "INGESTING",
  "PROPAGATING",
  "SCREENING",
  "ASSESSING",
  "BENCHMARKING",
  "COMPLETED",
];

const DEFAULT_WEIGHTS: PrioritisationWeights = {
  miss_distance: 30,
  relative_velocity: 15,
  element_age: 20,
  propagation_horizon: 10,
  covariance_missing: 10,
  asset_criticality: 15,
};

const WEIGHT_LABELS: Record<keyof PrioritisationWeights, string> = {
  miss_distance: "Miss Distance Proximity",
  relative_velocity: "Relative Speed",
  element_age: "Stale Element Urgency",
  propagation_horizon: "Near-Term TCA Horizon",
  covariance_missing: "Missing Covariance Boost",
  asset_criticality: "Watchlist / Payload Criticality",
};

export default function NewRunPage() {
  const router = useRouter();
  const sourcesQuery = useQuery({ queryKey: ["sources"], queryFn: () => api.listSources() });
  const watchlistsQuery = useQuery({
    queryKey: ["watchlists"],
    queryFn: () => api.listWatchlists(),
  });

  const [sourceId, setSourceId] = useState("");
  const [watchlistId, setWatchlistId] = useState("");
  const [horizonHours, setHorizonHours] = useState(24);
  const [stepSeconds, setStepSeconds] = useState(60);
  const [thresholdKm, setThresholdKm] = useState(15);
  const [watchlistOnly, setWatchlistOnly] = useState(false);
  const [weights, setWeights] = useState<PrioritisationWeights>(DEFAULT_WEIGHTS);

  const [activeRunId, setActiveRunId] = useState<string | null>(null);
  const [progress, setProgress] = useState<RunProgressFrame | null>(null);

  const sources = useMemo(() => sourcesQuery.data?.items || [], [sourcesQuery.data?.items]);
  const watchlists = watchlistsQuery.data?.items || [];

  useEffect(() => {
    if (!sourceId && sources.length > 0) {
      setSourceId(sources[0].id);
    }
  }, [sourceId, sources]);

  useEffect(() => {
    if (!activeRunId) return;
    return subscribeRunStream(activeRunId, (frame) => {
      setProgress(frame);
      if (frame.status === "COMPLETED") {
        setTimeout(() => router.push(`/runs/${activeRunId}`), 600);
      }
    });
  }, [activeRunId, router]);

  const sumWeights = Object.values(weights).reduce((a, b) => a + b, 0) || 1;
  const normalizedWeights: PrioritisationWeights = {
    miss_distance: weights.miss_distance / sumWeights,
    relative_velocity: weights.relative_velocity / sumWeights,
    element_age: weights.element_age / sumWeights,
    propagation_horizon: weights.propagation_horizon / sumWeights,
    covariance_missing: weights.covariance_missing / sumWeights,
    asset_criticality: weights.asset_criticality / sumWeights,
  };

  const launchMutation = useMutation({
    mutationFn: () =>
      api.createRun({
        source_id: sourceId,
        watchlist_id: watchlistId || null,
        horizon_hours: horizonHours,
        step_seconds: stepSeconds,
        threshold_km: thresholdKm,
        watchlist_only: watchlistOnly,
        weights: normalizedWeights,
      }),
    onSuccess: (res) => {
      setActiveRunId(res.run_id);
      setProgress({ run_id: res.run_id, stage: res.stage, status: res.status });
    },
  });

  function handleSubmit(e: FormEvent) {
    e.preventDefault();
    if (!sourceId) return;
    launchMutation.mutate();
  }

  const currentStageIdx = progress ? Math.max(0, STAGES.indexOf(progress.stage)) : -1;

  return (
    <div className="max-w-4xl mx-auto space-y-6">
      <div>
        <h1 className="text-2xl font-semibold text-white tracking-tight">
          Screening Run Builder
        </h1>
        <p className="text-sm text-slate-400">
          Configure SGP4 propagation grid, miss-distance threshold, watchlist, and normalised prioritisation weights.
        </p>
      </div>

      <form onSubmit={handleSubmit} className="space-y-6">
        <div className="bg-panel border border-slate-800 rounded-xl p-5 grid grid-cols-1 md:grid-cols-2 gap-4">
          <div>
            <label className="block text-xs text-slate-400 mb-1">Catalog Snapshot *</label>
            <select
              value={sourceId}
              onChange={(e) => setSourceId(e.target.value)}
              className="w-full bg-slate-950 border border-slate-800 rounded-lg px-3 py-2 text-sm text-white"
              required
            >
              {sources.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.source_name} ({s.accepted_count} objects • {s.format})
                </option>
              ))}
            </select>
          </div>

          <div>
            <label className="block text-xs text-slate-400 mb-1">Watchlist (Optional)</label>
            <select
              value={watchlistId}
              onChange={(e) => setWatchlistId(e.target.value)}
              className="w-full bg-slate-950 border border-slate-800 rounded-lg px-3 py-2 text-sm text-white"
            >
              <option value="">None (All-vs-All Screening)</option>
              {watchlists.map((w) => (
                <option key={w.id} value={w.id}>
                  {w.name} ({w.norad_ids.length} assets)
                </option>
              ))}
            </select>
          </div>

          <div>
            <label className="block text-xs text-slate-400 mb-1">
              Screening Horizon: <span className="font-mono text-sky-300">{horizonHours}h</span>
            </label>
            <input
              type="range"
              min={1}
              max={168}
              value={horizonHours}
              onChange={(e) => setHorizonHours(Number(e.target.value))}
              className="w-full accent-sky-400"
            />
          </div>

          <div>
            <label className="block text-xs text-slate-400 mb-1">
              Coarse Step: <span className="font-mono text-sky-300">{stepSeconds}s</span>
            </label>
            <input
              type="range"
              min={10}
              max={300}
              step={10}
              value={stepSeconds}
              onChange={(e) => setStepSeconds(Number(e.target.value))}
              className="w-full accent-sky-400"
            />
          </div>

          <div>
            <label className="block text-xs text-slate-400 mb-1">
              Miss Threshold: <span className="font-mono text-sky-300">{thresholdKm} km</span>
            </label>
            <input
              type="number"
              min={0.5}
              max={100}
              step={0.5}
              value={thresholdKm}
              onChange={(e) => setThresholdKm(Number(e.target.value))}
              className="w-full bg-slate-950 border border-slate-800 rounded-lg px-3 py-2 text-sm text-white font-mono"
            />
          </div>

          <div className="flex items-end pb-2">
            <label className="flex items-center gap-2 text-sm text-slate-300 cursor-pointer">
              <input
                type="checkbox"
                checked={watchlistOnly}
                onChange={(e) => setWatchlistOnly(e.target.checked)}
                disabled={!watchlistId}
                className="accent-sky-400"
              />
              Screen watchlist primaries only
            </label>
          </div>
        </div>

        {/* Interactive Weight Sliders */}
        <div className="bg-panel border border-slate-800 rounded-xl p-5 space-y-4">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2 text-sm font-semibold text-white">
              <Sliders className="h-4 w-4 text-sky-400" />
              Observation Prioritisation Weights (Auto-Normalised to 100%)
            </div>
            <span className="text-xs font-mono text-emerald-300">
              Total: 100.0%
            </span>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {(Object.keys(WEIGHT_LABELS) as Array<keyof PrioritisationWeights>).map((key) => {
              const pct = normalizedWeights[key] * 100;
              return (
                <div key={key} className="space-y-1">
                  <div className="flex justify-between text-xs">
                    <span className="text-slate-300">{WEIGHT_LABELS[key]}</span>
                    <span className="font-mono text-sky-300">{pct.toFixed(1)}%</span>
                  </div>
                  <input
                    type="range"
                    min={0}
                    max={100}
                    value={weights[key]}
                    onChange={(e) =>
                      setWeights((prev) => ({ ...prev, [key]: Number(e.target.value) }))
                    }
                    className="w-full accent-sky-400"
                  />
                </div>
              );
            })}
          </div>
        </div>

        <div className="flex items-center justify-end gap-3">
          <button
            type="submit"
            disabled={!sourceId || launchMutation.isPending || Boolean(activeRunId)}
            className="px-5 py-2.5 rounded-lg bg-sky-500 hover:bg-sky-400 disabled:opacity-50 text-slate-950 font-semibold text-sm flex items-center gap-2"
          >
            <Play className="h-4 w-4" />
            {launchMutation.isPending ? "Launching..." : "Launch Screening Pipeline"}
          </button>
        </div>
      </form>

      {/* Live SSE Pipeline Progress */}
      {progress && (
        <div className="bg-panel border border-sky-500/40 rounded-xl p-5 space-y-3">
          <div className="flex items-center justify-between">
            <span className="text-sm font-semibold text-white">
              Live Pipeline Execution ({progress.stage})
            </span>
            <span className="text-xs font-mono text-sky-300">{progress.status}</span>
          </div>
          <div className="grid grid-cols-7 gap-1.5">
            {STAGES.map((st, idx) => {
              const done = currentStageIdx >= idx;
              return (
                <div
                  key={st}
                  className={`rounded px-2 py-1.5 text-center text-[10px] font-mono border ${
                    done
                      ? "bg-sky-500/20 border-sky-400/50 text-sky-200"
                      : "bg-slate-950 border-slate-800 text-slate-500"
                  }`}
                >
                  {st === "COMPLETED" && done && (
                    <CheckCircle2 className="h-3 w-3 inline mr-1 text-emerald-400" />
                  )}
                  {st}
                </div>
              );
            })}
          </div>
          {progress.error_message && (
            <p className="text-xs text-rose-400 font-mono">{progress.error_message}</p>
          )}
        </div>
      )}
    </div>
  );
}
