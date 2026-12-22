"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CloudDownload, FileWarning, Search, Upload } from "lucide-react";
import { FormEvent, useState } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { api } from "@/lib/api";
import { formatUtc } from "@/lib/formatters";
import type { DataSourceOut } from "@/lib/types";

export default function CatalogPage() {
  const qc = useQueryClient();
  const [search, setSearch] = useState("");
  const [objectType, setObjectType] = useState("");
  const [staleOnly, setStaleOnly] = useState(false);
  const [selectedSourceId, setSelectedSourceId] = useState<string>("");

  const [celestrakGroup, setCelestrakGroup] = useState("stations");
  const [celestrakLimit, setCelestrakLimit] = useState(150);

  const [catalogFile, setCatalogFile] = useState<File | null>(null);
  const [covFile, setCovFile] = useState<File | null>(null);
  const [sourceName, setSourceName] = useState("");
  const [activeRejectionSource, setActiveRejectionSource] = useState<DataSourceOut | null>(null);

  const sourcesQuery = useQuery({
    queryKey: ["sources"],
    queryFn: () => api.listSources(),
  });

  const objectsQuery = useQuery({
    queryKey: ["objects", search, objectType, staleOnly, selectedSourceId],
    queryFn: () =>
      api.listObjects({
        search: search || undefined,
        object_type: objectType || undefined,
        source_id: selectedSourceId || undefined,
        stale_only: staleOnly,
        limit: 100,
      }),
  });

  const uploadMutation = useMutation({
    mutationFn: () => {
      if (!catalogFile) throw new Error("Select an OMM or TLE file");
      return api.uploadCatalog(catalogFile, covFile, sourceName || undefined);
    },
    onSuccess: () => {
      setCatalogFile(null);
      setCovFile(null);
      setSourceName("");
      qc.invalidateQueries({ queryKey: ["sources"] });
      qc.invalidateQueries({ queryKey: ["objects"] });
    },
  });

  const celestrakMutation = useMutation({
    mutationFn: () => api.ingestCelestrak(celestrakGroup, celestrakLimit),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["sources"] });
      qc.invalidateQueries({ queryKey: ["objects"] });
    },
  });

  const sources = sourcesQuery.data?.items || [];
  const objects = objectsQuery.data?.items || [];

  // Build freshness age histogram across loaded objects
  const ageBuckets = [
    { label: "< 24h", count: 0 },
    { label: "24–72h", count: 0 },
    { label: "3–7d", count: 0 },
    { label: "> 7d", count: 0 },
  ];
  const nowMs = Date.now();
  for (const obj of objects) {
    if (!obj.latest_epoch_utc) continue;
    const ageH = Math.abs(nowMs - new Date(obj.latest_epoch_utc).getTime()) / 3600000;
    if (ageH < 24) ageBuckets[0].count++;
    else if (ageH <= 72) ageBuckets[1].count++;
    else if (ageH <= 168) ageBuckets[2].count++;
    else ageBuckets[3].count++;
  }

  function handleUpload(e: FormEvent) {
    e.preventDefault();
    uploadMutation.mutate();
  }

  function downloadRejections(src: DataSourceOut) {
    const blob = new Blob([JSON.stringify(src.rejection_report, null, 2)], {
      type: "application/json",
    });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `rejection_report_${src.id}.json`;
    a.click();
    URL.revokeObjectURL(url);
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold text-white tracking-tight">
          Data Catalog &amp; Freshness
        </h1>
        <p className="text-sm text-slate-400">
          OMM-first catalog ingestion (6-digit NORAD ready), SHA-256 snapshot provenance, and rejection auditing.
        </p>
      </div>

      {/* Ingestion Cards */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <form
          onSubmit={handleUpload}
          className="bg-panel border border-slate-800 rounded-xl p-5 space-y-4"
        >
          <div className="flex items-center gap-2 text-white font-semibold text-sm">
            <Upload className="h-4 w-4 text-sky-400" />
            Upload Local Catalog (OMM JSON/CSV/XML or TLE)
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label className="block text-xs text-slate-400 mb-1">Catalog File *</label>
              <input
                type="file"
                accept=".json,.csv,.xml,.tle,.txt"
                onChange={(e) => setCatalogFile(e.target.files?.[0] || null)}
                className="block w-full text-xs text-slate-300 file:mr-3 file:py-1.5 file:px-3 file:rounded-md file:border-0 file:bg-slate-800 file:text-sky-300 hover:file:bg-slate-700"
              />
            </div>
            <div>
              <label className="block text-xs text-slate-400 mb-1">
                Optional CDM Covariance JSON
              </label>
              <input
                type="file"
                accept=".json"
                onChange={(e) => setCovFile(e.target.files?.[0] || null)}
                className="block w-full text-xs text-slate-300 file:mr-3 file:py-1.5 file:px-3 file:rounded-md file:border-0 file:bg-slate-800 file:text-emerald-300 hover:file:bg-slate-700"
              />
            </div>
          </div>
          <div className="flex items-center gap-3">
            <input
              type="text"
              placeholder="Optional snapshot label (e.g. fleet_omm_dec07)"
              value={sourceName}
              onChange={(e) => setSourceName(e.target.value)}
              className="flex-1 bg-slate-950 border border-slate-800 rounded-lg px-3 py-2 text-sm text-white placeholder-slate-500"
            />
            <button
              type="submit"
              disabled={!catalogFile || uploadMutation.isPending}
              className="px-4 py-2 rounded-lg bg-sky-500 hover:bg-sky-400 disabled:opacity-50 text-slate-950 font-semibold text-sm"
            >
              {uploadMutation.isPending ? "Ingesting..." : "Ingest Snapshot"}
            </button>
          </div>
          {uploadMutation.isError && (
            <p className="text-xs text-rose-400">{(uploadMutation.error as Error).message}</p>
          )}
        </form>

        <div className="bg-panel border border-slate-800 rounded-xl p-5 space-y-4">
          <div className="flex items-center gap-2 text-white font-semibold text-sm">
            <CloudDownload className="h-4 w-4 text-emerald-400" />
            Sync Live CelesTrak GP (OMM JSON)
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block text-xs text-slate-400 mb-1">Catalog Group</label>
              <select
                value={celestrakGroup}
                onChange={(e) => setCelestrakGroup(e.target.value)}
                className="w-full bg-slate-950 border border-slate-800 rounded-lg px-3 py-2 text-sm text-white"
              >
                <option value="stations">stations</option>
                <option value="active">active</option>
                <option value="starlink">starlink</option>
                <option value="cosmos-2251-debris">cosmos-2251-debris</option>
              </select>
            </div>
            <div>
              <label className="block text-xs text-slate-400 mb-1">Max Objects</label>
              <input
                type="number"
                min={10}
                max={5000}
                value={celestrakLimit}
                onChange={(e) => setCelestrakLimit(Number(e.target.value))}
                className="w-full bg-slate-950 border border-slate-800 rounded-lg px-3 py-2 text-sm text-white font-mono"
              />
            </div>
          </div>
          <div className="flex items-center justify-between">
            <span className="text-xs text-slate-400">
              Uses HTTP ETag caching &amp; rate-limit backoff.
            </span>
            <button
              type="button"
              onClick={() => celestrakMutation.mutate()}
              disabled={celestrakMutation.isPending}
              className="px-4 py-2 rounded-lg bg-emerald-500 hover:bg-emerald-400 disabled:opacity-50 text-slate-950 font-semibold text-sm"
            >
              {celestrakMutation.isPending ? "Queuing..." : "Fetch CelesTrak"}
            </button>
          </div>
        </div>
      </div>

      {/* Snapshots & Freshness Histogram */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <div className="lg:col-span-2 bg-panel border border-slate-800 rounded-xl overflow-hidden">
          <div className="px-4 py-3 border-b border-slate-800">
            <h2 className="text-sm font-semibold text-white">Immutable Catalog Snapshots</h2>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead>
                <tr className="text-left text-slate-400 border-b border-slate-800 bg-slate-950/40">
                  <th className="px-4 py-2">Name</th>
                  <th className="px-4 py-2">Format</th>
                  <th className="px-4 py-2">SHA-256</th>
                  <th className="px-4 py-2 text-right">Accepted</th>
                  <th className="px-4 py-2 text-right">Rejected</th>
                  <th className="px-4 py-2 text-right">Stale</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70 font-mono">
                {sources.map((src) => (
                  <tr
                    key={src.id}
                    onClick={() => setSelectedSourceId(selectedSourceId === src.id ? "" : src.id)}
                    className={`cursor-pointer hover:bg-panelHover/60 ${
                      selectedSourceId === src.id ? "bg-sky-950/30" : ""
                    }`}
                  >
                    <td className="px-4 py-2.5 text-slate-100 font-sans font-medium">
                      {src.source_name}
                    </td>
                    <td className="px-4 py-2.5 text-slate-300">{src.format}</td>
                    <td className="px-4 py-2.5 text-slate-400">
                      {src.sha256_hash.slice(0, 12)}…
                    </td>
                    <td className="px-4 py-2.5 text-right text-emerald-300">
                      {src.accepted_count}
                    </td>
                    <td className="px-4 py-2.5 text-right">
                      {src.rejected_count > 0 ? (
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            setActiveRejectionSource(src);
                          }}
                          className="text-amber-300 underline inline-flex items-center gap-1"
                        >
                          <FileWarning className="h-3 w-3" />
                          {src.rejected_count}
                        </button>
                      ) : (
                        <span className="text-slate-500">0</span>
                      )}
                    </td>
                    <td className="px-4 py-2.5 text-right text-rose-300">
                      {src.stale_object_count}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>

        <div className="bg-panel border border-slate-800 rounded-xl p-4">
          <h2 className="text-sm font-semibold text-white mb-1">Element Age Distribution</h2>
          <p className="text-xs text-slate-400 mb-3">
            Objects exceeding 72h age trigger STALE_TLE urgency indicators.
          </p>
          <div className="h-44 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={ageBuckets}>
                <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                <XAxis dataKey="label" stroke="#94a3b8" tick={{ fontSize: 11 }} />
                <YAxis stroke="#94a3b8" tick={{ fontSize: 11 }} />
                <Tooltip
                  contentStyle={{
                    backgroundColor: "#0f172a",
                    borderColor: "#334155",
                    fontSize: "12px",
                  }}
                />
                <Bar dataKey="count" name="Objects" fill="#38bdf8" radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>
      </div>

      {/* Rejection Report Drawer */}
      {activeRejectionSource && (
        <div className="bg-amber-950/30 border border-amber-500/40 rounded-xl p-4 space-y-2">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold text-amber-200">
              Rejection Report — {activeRejectionSource.source_name} (
              {activeRejectionSource.rejected_count} quarantined)
            </h3>
            <div className="flex gap-2">
              <button
                type="button"
                onClick={() => downloadRejections(activeRejectionSource)}
                className="text-xs px-2.5 py-1 rounded bg-amber-500/20 text-amber-200 border border-amber-500/40"
              >
                Download JSON
              </button>
              <button
                type="button"
                onClick={() => setActiveRejectionSource(null)}
                className="text-xs text-slate-400 hover:text-white"
              >
                Close
              </button>
            </div>
          </div>
          <div className="max-h-48 overflow-y-auto text-xs font-mono space-y-1">
            {activeRejectionSource.rejection_report.map((r, i) => (
              <div key={i} className="text-amber-100/90">
                Line {r.line_number} [{r.raw_identifier || "—"}]: {r.reason}
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Searchable Object Explorer */}
      <div className="bg-panel border border-slate-800 rounded-xl overflow-hidden">
        <div className="px-4 py-3 border-b border-slate-800 flex flex-wrap items-center justify-between gap-3">
          <h2 className="text-sm font-semibold text-white">
            Orbital Object Explorer ({objectsQuery.data?.total ?? 0})
          </h2>
          <div className="flex flex-wrap items-center gap-2">
            <div className="relative">
              <Search className="h-3.5 w-3.5 text-slate-400 absolute left-2.5 top-2.5" />
              <input
                type="text"
                placeholder="Search NORAD ID (5-6+ digits) or name..."
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                className="bg-slate-950 border border-slate-800 rounded-lg pl-8 pr-3 py-1.5 text-xs text-white w-64"
              />
            </div>
            <select
              value={objectType}
              onChange={(e) => setObjectType(e.target.value)}
              className="bg-slate-950 border border-slate-800 rounded-lg px-2.5 py-1.5 text-xs text-slate-200"
            >
              <option value="">All Types</option>
              <option value="PAYLOAD">PAYLOAD</option>
              <option value="DEBRIS">DEBRIS</option>
              <option value="ROCKET_BODY">ROCKET_BODY</option>
              <option value="UNKNOWN">UNKNOWN</option>
            </select>
            <label className="flex items-center gap-1.5 text-xs text-slate-300 cursor-pointer">
              <input
                type="checkbox"
                checked={staleOnly}
                onChange={(e) => setStaleOnly(e.target.checked)}
                className="accent-amber-400"
              />
              Stale only (&gt;72h)
            </label>
          </div>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-xs">
            <thead>
              <tr className="text-left text-slate-400 border-b border-slate-800 bg-slate-950/40">
                <th className="px-4 py-2">NORAD ID</th>
                <th className="px-4 py-2">Object Name</th>
                <th className="px-4 py-2">Type</th>
                <th className="px-4 py-2">Epoch (UTC)</th>
                <th className="px-4 py-2 text-right">Perigee / Apogee (km)</th>
                <th className="px-4 py-2 text-right">Inclination</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70 font-mono">
              {objects.map((obj) => (
                <tr key={obj.id} className="hover:bg-panelHover/60">
                  <td className="px-4 py-2 text-sky-300 font-semibold">{obj.norad_id}</td>
                  <td className="px-4 py-2 font-sans text-slate-100">{obj.name}</td>
                  <td className="px-4 py-2 text-slate-300">{obj.object_type}</td>
                  <td className="px-4 py-2">
                    <span className={obj.is_stale ? "text-amber-300" : "text-slate-300"}>
                      {formatUtc(obj.latest_epoch_utc)}
                    </span>
                  </td>
                  <td className="px-4 py-2 text-right text-slate-300">
                    {obj.perigee_km?.toFixed(1)} / {obj.apogee_km?.toFixed(1)}
                  </td>
                  <td className="px-4 py-2 text-right text-slate-300">
                    {obj.inclination_deg?.toFixed(2)}°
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
