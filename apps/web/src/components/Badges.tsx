import type { QualityFlags } from "@/lib/types";

export function UncertaintyBadge({ mode }: { mode: string }) {
  if (mode === "COVARIANCE_AVAILABLE") {
    return (
      <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded text-[11px] font-mono font-medium bg-emerald-500/15 text-emerald-300 border border-emerald-500/40">
        COVARIANCE_AVAILABLE
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded text-[11px] font-mono font-medium bg-amber-500/15 text-amber-300 border border-amber-500/40">
      PROXY_ONLY
    </span>
  );
}

export function RunStatusBadge({ status }: { status: string }) {
  const styles: Record<string, string> = {
    COMPLETED: "bg-emerald-500/15 text-emerald-300 border-emerald-500/40",
    RUNNING: "bg-sky-500/15 text-sky-300 border-sky-500/40",
    QUEUED: "bg-slate-700/60 text-slate-300 border-slate-600",
    FAILED: "bg-rose-500/15 text-rose-300 border-rose-500/40",
  };
  return (
    <span
      className={`inline-flex items-center px-2 py-0.5 rounded text-[11px] font-mono font-medium border ${
        styles[status] || styles.QUEUED
      }`}
    >
      {status}
    </span>
  );
}

export function QualityFlagsBadges({ flags }: { flags: QualityFlags }) {
  return (
    <div className="flex flex-wrap gap-1">
      {flags.watchlist_hit && (
        <span className="px-1.5 py-0.5 rounded text-[10px] font-mono bg-sky-500/15 text-sky-300 border border-sky-500/30">
          WATCHLIST
        </span>
      )}
      {flags.stale_data_flag && (
        <span className="px-1.5 py-0.5 rounded text-[10px] font-mono bg-rose-500/15 text-rose-300 border border-rose-500/30">
          STALE_TLE
        </span>
      )}
      {flags.drag_sensitivity_flag && (
        <span className="px-1.5 py-0.5 rounded text-[10px] font-mono bg-orange-500/15 text-orange-300 border border-orange-500/30">
          HIGH_DRAG
        </span>
      )}
      {flags.covariance_rejected_reason && (
        <span
          title={flags.covariance_rejected_reason}
          className="px-1.5 py-0.5 rounded text-[10px] font-mono bg-yellow-500/15 text-yellow-300 border border-yellow-500/30"
        >
          COV_REJECTED
        </span>
      )}
    </div>
  );
}

export function RankDeltaBadge({
  proposedRank,
  baselineRank,
}: {
  proposedRank: number;
  baselineRank?: number;
}) {
  if (baselineRank === undefined) return <span className="text-slate-500 font-mono text-xs">—</span>;
  const delta = baselineRank - proposedRank;
  if (delta === 0) {
    return <span className="text-slate-400 font-mono text-xs">0</span>;
  }
  if (delta > 0) {
    return (
      <span className="text-emerald-300 font-mono text-xs font-semibold">
        +{delta}
      </span>
    );
  }
  return <span className="text-rose-300 font-mono text-xs font-semibold">{delta}</span>;
}
