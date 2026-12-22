"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import { ArrowLeft, Globe2, Info, Send, Sparkles } from "lucide-react";
import dynamic from "next/dynamic";
import Link from "next/link";
import { useParams } from "next/navigation";
import { FormEvent, useState } from "react";

import { QualityFlagsBadges, UncertaintyBadge } from "@/components/Badges";
import { FactorBreakdownChart } from "@/components/FactorBreakdownChart";
import { SeparationPlot } from "@/components/SeparationPlot";
import { api } from "@/lib/api";
import { formatPc, formatUtc } from "@/lib/formatters";

const OrbitGlobe3D = dynamic(
  () => import("@/components/OrbitGlobe3D").then((m) => m.OrbitGlobe3D),
  {
    ssr: false,
    loading: () => (
      <div className="bg-panel border border-slate-800 rounded-xl h-[460px] flex items-center justify-center text-xs text-slate-400">
        Initializing 3D ECI Globe...
      </div>
    ),
  }
);

export default function EventDetailPage() {
  const params = useParams<{ id: string }>();
  const eventId = params.id;
  const [question, setQuestion] = useState("");

  const detailQuery = useQuery({
    queryKey: ["event-detail", eventId],
    queryFn: () => api.getEventDetail(eventId),
  });

  const geomQuery = useQuery({
    queryKey: ["event-geometry", eventId],
    queryFn: () => api.getEventGeometry(eventId),
  });

  const askMutation = useMutation({
    mutationFn: (q: string) => api.askEventCopilot(eventId, q),
  });

  function handleAsk(e: FormEvent) {
    e.preventDefault();
    if (!question.trim()) return;
    askMutation.mutate(question.trim());
  }

  if (detailQuery.isLoading) {
    return <div className="text-sm text-slate-400">Loading event telemetry...</div>;
  }

  if (detailQuery.isError || !detailQuery.data) {
    return (
      <div className="text-sm text-rose-400">
        Failed to load conjunction event: {(detailQuery.error as Error)?.message}
      </div>
    );
  }

  const detail = detailQuery.data;
  const ev = detail.event;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <Link
            href={`/runs/${ev.run_id}`}
            className="inline-flex items-center gap-1.5 text-xs text-sky-400 hover:text-sky-300 mb-2"
          >
            <ArrowLeft className="h-3.5 w-3.5" />
            Back to Conjunction Explorer
          </Link>
          <div className="flex flex-wrap items-center gap-3">
            <h1 className="text-xl font-semibold text-white">
              {ev.object_a_name} ({ev.object_a_norad_id}) vs {ev.object_b_name} (
              {ev.object_b_norad_id})
            </h1>
            <UncertaintyBadge mode={ev.uncertainty_mode} />
          </div>
          <p className="text-xs font-mono text-slate-400 mt-1">
            TCA: {formatUtc(ev.tca_utc)} • Rank #{ev.priority_rank} • Score{" "}
            {ev.priority_score.toFixed(2)} / 100
          </p>
        </div>

        <QualityFlagsBadges flags={ev.quality_flags} />
      </div>

      {/* Plain-English Rationale & Uncertainty Caveat */}
      <div className="bg-panel border border-slate-800 rounded-xl p-4 space-y-2">
        <div className="flex items-start gap-2.5">
          <Info className="h-4 w-4 text-sky-400 shrink-0 mt-0.5" />
          <div className="space-y-1">
            <p className="text-sm text-slate-100">{ev.explanation_text}</p>
            <p className="text-xs text-amber-200/90 font-mono">{detail.caveat}</p>
          </div>
        </div>
      </div>

      {/* Key Metrics & RIC Breakdown */}
      <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-6 gap-3">
        <div className="bg-panel border border-slate-800 rounded-lg p-3">
          <div className="text-[11px] text-slate-400">Miss Distance</div>
          <div className="text-base font-mono font-bold text-sky-300">
            {ev.miss_distance_km.toFixed(4)} km
          </div>
        </div>
        <div className="bg-panel border border-slate-800 rounded-lg p-3">
          <div className="text-[11px] text-slate-400">Rel. Velocity</div>
          <div className="text-base font-mono font-bold text-white">
            {ev.relative_velocity_km_s.toFixed(3)} km/s
          </div>
        </div>
        <div className="bg-panel border border-slate-800 rounded-lg p-3">
          <div className="text-[11px] text-slate-400">RIC (R / I / C km)</div>
          <div className="text-xs font-mono text-slate-200 mt-1">
            {ev.ric_miss_json.radial_km.toFixed(2)} / {ev.ric_miss_json.in_track_km.toFixed(2)} /{" "}
            {ev.ric_miss_json.cross_track_km.toFixed(2)}
          </div>
        </div>
        <div className="bg-panel border border-slate-800 rounded-lg p-3">
          <div className="text-[11px] text-slate-400">Formal Pc</div>
          <div className="text-xs font-mono font-semibold text-amber-300 mt-1">
            {formatPc(ev.formal_pc, ev.uncertainty_mode)}
          </div>
        </div>
        <div className="bg-panel border border-slate-800 rounded-lg p-3">
          <div className="text-[11px] text-slate-400">Proxy Unc. Index</div>
          <div className="text-base font-mono font-bold text-white">
            {ev.proxy_uncertainty_index.toFixed(3)}
          </div>
        </div>
        <div className="bg-panel border border-slate-800 rounded-lg p-3">
          <div className="text-[11px] text-slate-400">Baseline Ranks</div>
          <div className="text-xs font-mono text-slate-300 mt-1">
            Dist #{detail.baseline_ranks.distance_only ?? "—"} • Rule #
            {detail.baseline_ranks.rule_based ?? "—"}
          </div>
        </div>
      </div>

      {/* Overhead Geographic Location Card */}
      {geomQuery.data?.tca_geodetic && (
        <div className="bg-panel border border-amber-500/30 rounded-xl p-4 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-start gap-2.5">
            <Globe2 className="h-4 w-4 text-amber-400 shrink-0 mt-0.5" />
            <div>
              <div className="text-sm font-semibold text-white">
                Overhead Location at TCA:{" "}
                <span className="text-amber-300">
                  {geomQuery.data.tca_geodetic.region_label}
                </span>
              </div>
              <p className="text-xs text-slate-400 mt-0.5">
                Sub-conjunction nadir point directly beneath the orbital crossing at{" "}
                {geomQuery.data.tca_geodetic.alt_km.toFixed(1)} km altitude (orbital altitude only; not a ground impact footprint).
              </p>
            </div>
          </div>
          <div className="text-xs font-mono text-amber-200 bg-slate-950 px-3 py-1.5 rounded-lg border border-slate-800">
            {geomQuery.data.tca_geodetic.lat_deg >= 0 ? "+" : ""}
            {geomQuery.data.tca_geodetic.lat_deg.toFixed(2)}° lat,{" "}
            {geomQuery.data.tca_geodetic.lon_deg >= 0 ? "+" : ""}
            {geomQuery.data.tca_geodetic.lon_deg.toFixed(2)}° lon
          </div>
        </div>
      )}

      {/* Split View: 3D Globe (Left) + Analytical Charts (Right) */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="space-y-4">
          {geomQuery.data ? (
            <OrbitGlobe3D
              geometry={geomQuery.data}
              nameA={ev.object_a_name}
              nameB={ev.object_b_name}
            />
          ) : (
            <div className="bg-panel border border-slate-800 rounded-xl h-[460px] flex items-center justify-center text-xs text-slate-400">
              Computing SGP4 encounter trajectory...
            </div>
          )}

          <div className="bg-panel border border-slate-800 rounded-xl p-4 text-xs font-mono space-y-1.5 text-slate-300">
            <div className="text-slate-400 font-sans font-semibold mb-1">
              Element Set Lineage
            </div>
            <div>
              {ev.object_a_name} ({ev.object_a_norad_id}) epoch:{" "}
              {formatUtc(detail.element_a_epoch_utc)} (age {detail.element_age_hours_a.toFixed(1)}h)
            </div>
            <div>
              {ev.object_b_name} ({ev.object_b_norad_id}) epoch:{" "}
              {formatUtc(detail.element_b_epoch_utc)} (age {detail.element_age_hours_b.toFixed(1)}h)
            </div>
          </div>
        </div>

        <div className="space-y-6">
          {geomQuery.data && <SeparationPlot series={geomQuery.data.separation_series} />}
          <FactorBreakdownChart
            factors={detail.factor_breakdown}
            totalScore={ev.priority_score}
          />

          {/* Grounded Gemini AI Analyst Q&A */}
          <div className="bg-panel border border-indigo-500/40 rounded-xl p-4 space-y-3">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2 text-sm font-semibold text-white">
                <Sparkles className="h-4 w-4 text-indigo-400" />
                Ask OrbitalGuard AI Analyst
              </div>
              <span className="text-[11px] font-mono text-indigo-300">
                Grounded in telemetry
              </span>
            </div>

            <div className="flex flex-wrap gap-1.5">
              {[
                "Why did this event get this priority score?",
                "How reliable is this prediction?",
                "What country or ocean is directly underneath at TCA?",
              ].map((preset) => (
                <button
                  key={preset}
                  type="button"
                  onClick={() => {
                    setQuestion(preset);
                    askMutation.mutate(preset);
                  }}
                  className="text-[11px] px-2.5 py-1 rounded-md bg-slate-900 hover:bg-slate-800 border border-slate-700 text-slate-300"
                >
                  {preset}
                </button>
              ))}
            </div>

            <form onSubmit={handleAsk} className="flex gap-2">
              <input
                type="text"
                value={question}
                onChange={(e) => setQuestion(e.target.value)}
                placeholder="Ask a question about this conjunction..."
                className="flex-1 bg-slate-950 border border-slate-800 rounded-lg px-3 py-2 text-xs text-white placeholder-slate-500"
              />
              <button
                type="submit"
                disabled={askMutation.isPending || !question.trim()}
                className="px-3 py-2 rounded-lg bg-indigo-500 hover:bg-indigo-400 disabled:opacity-50 text-white text-xs font-semibold flex items-center gap-1"
              >
                <Send className="h-3.5 w-3.5" />
                {askMutation.isPending ? "..." : "Ask"}
              </button>
            </form>

            {askMutation.isError && (
              <p className="text-xs text-rose-400">{(askMutation.error as Error).message}</p>
            )}
            {askMutation.data && (
              <div className="bg-slate-950/70 border border-slate-800 rounded-lg p-3 text-xs text-slate-100 whitespace-pre-line leading-relaxed">
                {askMutation.data.answer}
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
