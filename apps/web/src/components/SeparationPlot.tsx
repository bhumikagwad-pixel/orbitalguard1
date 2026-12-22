"use client";

import {
  CartesianGrid,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

interface Point {
  timestamp_utc: string;
  offset_seconds: number;
  distance_km: number;
  relative_velocity_km_s: number;
}

export function SeparationPlot({ series }: { series: Point[] }) {
  const data = series.map((p) => ({
    offset_min: Number((p.offset_seconds / 60).toFixed(2)),
    distance_km: Number(p.distance_km.toFixed(3)),
    rel_vel_km_s: Number(p.relative_velocity_km_s.toFixed(3)),
  }));

  return (
    <div className="bg-panel border border-slate-800 rounded-xl p-4">
      <div className="mb-3">
        <h3 className="text-sm font-semibold text-white">
          Relative Separation Curve (TCA ± 15 min)
        </h3>
        <p className="text-xs text-slate-400">
          Euclidean distance in TEME frame across encounter window.
        </p>
      </div>
      <div className="h-56 w-full">
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={data} margin={{ top: 8, right: 16, left: 0, bottom: 8 }}>
            <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
            <XAxis
              dataKey="offset_min"
              stroke="#94a3b8"
              tick={{ fontSize: 11 }}
              unit="m"
            />
            <YAxis stroke="#94a3b8" tick={{ fontSize: 11 }} unit=" km" />
            <Tooltip
              contentStyle={{
                backgroundColor: "#0f172a",
                borderColor: "#334155",
                fontSize: "12px",
              }}
            />
            <ReferenceLine x={0} stroke="#fbbf24" strokeDasharray="4 4" label="TCA" />
            <Line
              type="monotone"
              dataKey="distance_km"
              name="Separation (km)"
              stroke="#38bdf8"
              strokeWidth={2}
              dot={false}
            />
          </LineChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}
