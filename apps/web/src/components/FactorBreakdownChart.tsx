"use client";

import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import type { FactorContribution } from "@/lib/types";

const LABELS: Record<string, string> = {
  miss_distance: "Miss Distance",
  relative_velocity: "Rel. Velocity",
  element_age: "Element Age",
  propagation_horizon: "TCA Horizon",
  covariance_missing: "Missing Cov.",
  asset_criticality: "Asset Criticality",
};

const COLORS = ["#38bdf8", "#818cf8", "#fbbf24", "#34d399", "#f97316", "#f43f5e"];

export function FactorBreakdownChart({
  factors,
  totalScore,
}: {
  factors: FactorContribution[];
  totalScore: number;
}) {
  const data = factors.map((f) => ({
    name: LABELS[f.factor_name] || f.factor_name,
    points: Number(f.contribution_points.toFixed(2)),
    weightPct: Number((f.weight * 100).toFixed(1)),
    normPct: Number((f.normalized_value * 100).toFixed(1)),
    raw: String(f.raw_value),
  }));

  const reconciledSum = factors.reduce((acc, f) => acc + f.contribution_points, 0);

  return (
    <div className="bg-panel border border-slate-800 rounded-xl p-4 space-y-4">
      <div className="flex items-center justify-between">
        <div>
          <h3 className="text-sm font-semibold text-white">
            Explainable Factor Attribution
          </h3>
          <p className="text-xs text-slate-400">
            Weighted points reconcile identically to Priority Score.
          </p>
        </div>
        <div className="text-right font-mono">
          <div className="text-xs text-slate-400">Reconciled Sum</div>
          <div className="text-base font-bold text-sky-300">
            {reconciledSum.toFixed(2)} / {totalScore.toFixed(2)}
          </div>
        </div>
      </div>

      <div className="h-52 w-full">
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={data} layout="vertical" margin={{ top: 4, right: 20, left: 20, bottom: 4 }}>
            <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
            <XAxis type="number" stroke="#94a3b8" tick={{ fontSize: 11 }} />
            <YAxis
              type="category"
              dataKey="name"
              stroke="#cbd5e1"
              width={110}
              tick={{ fontSize: 11 }}
            />
            <Tooltip
              contentStyle={{
                backgroundColor: "#0f172a",
                borderColor: "#334155",
                fontSize: "12px",
              }}
            />
            <Bar dataKey="points" name="Contribution (pts)" radius={[0, 4, 4, 0]}>
              {data.map((_, idx) => (
                <Cell key={idx} fill={COLORS[idx % COLORS.length]} />
              ))}
            </Bar>
          </BarChart>
        </ResponsiveContainer>
      </div>

      <div className="overflow-x-auto">
        <table className="w-full text-xs font-mono border-collapse">
          <thead>
            <tr className="text-slate-400 border-b border-slate-800 text-left">
              <th className="py-1.5">Factor</th>
              <th className="py-1.5">Raw Input</th>
              <th className="py-1.5 text-right">Norm %</th>
              <th className="py-1.5 text-right">Weight %</th>
              <th className="py-1.5 text-right">Points</th>
            </tr>
          </thead>
          <tbody>
            {data.map((row) => (
              <tr key={row.name} className="border-b border-slate-800/60 text-slate-200">
                <td className="py-1.5">{row.name}</td>
                <td className="py-1.5 text-slate-400">{row.raw}</td>
                <td className="py-1.5 text-right">{row.normPct.toFixed(1)}%</td>
                <td className="py-1.5 text-right">{row.weightPct.toFixed(1)}%</td>
                <td className="py-1.5 text-right font-semibold text-sky-300">
                  +{row.points.toFixed(2)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
