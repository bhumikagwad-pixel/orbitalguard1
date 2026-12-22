"use client";

import { MapPin, Pause, Play, RotateCcw } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { feature } from "topojson-client";
import type { Topology, GeometryCollection } from "topojson-specification";
import countriesTopology from "world-atlas/countries-110m.json";

import type { EventGeometryOut } from "@/lib/types";

const EARTH_RADIUS_KM = 6378.135;
const SCALE = 1 / EARTH_RADIUS_KM;

interface CountryProps {
  name?: string;
}

interface CountryFeature {
  properties: CountryProps;
  geometry: {
    type: "Polygon" | "MultiPolygon";
    coordinates: number[][][] | number[][][][];
  };
}

function loadCountryFeatures(): CountryFeature[] {
  const topo = countriesTopology as unknown as Topology<{
    countries: GeometryCollection<CountryProps>;
  }>;
  const fc = feature(topo, topo.objects.countries);
  return fc.features as unknown as CountryFeature[];
}

function toSceneVec(km: number[]): THREE.Vector3 {
  if (!km || km.length < 3) return new THREE.Vector3(0, 0, 0);
  // Map TEME (X, Y, Z_north) to Three.js (X, Z_north -> Y_up, -Y)
  return new THREE.Vector3(km[0] * SCALE, km[2] * SCALE, -km[1] * SCALE);
}

function latLonToEarthLocal(latDeg: number, lonDeg: number, radius = 1.003): THREE.Vector3 {
  const lat = (latDeg * Math.PI) / 180;
  const lon = (lonDeg * Math.PI) / 180;
  const cosLat = Math.cos(lat);
  // Matches ECEF (x=cos*cos, y=cos*sin, z=sin) mapped via toSceneVec (X, Z_north, -Y)
  return new THREE.Vector3(
    radius * cosLat * Math.cos(lon),
    radius * Math.sin(lat),
    -radius * cosLat * Math.sin(lon)
  );
}

function buildEarthTexture(
  countries: CountryFeature[],
  highlightedCountry: string | null
): THREE.CanvasTexture {
  const canvas = document.createElement("canvas");
  canvas.width = 2048;
  canvas.height = 1024;
  const ctx = canvas.getContext("2d");
  if (!ctx) {
    return new THREE.CanvasTexture(canvas);
  }

  // Deep ocean background
  const oceanGrad = ctx.createLinearGradient(0, 0, 0, canvas.height);
  oceanGrad.addColorStop(0, "#091e3a");
  oceanGrad.addColorStop(0.5, "#061529");
  oceanGrad.addColorStop(1, "#091e3a");
  ctx.fillStyle = oceanGrad;
  ctx.fillRect(0, 0, canvas.width, canvas.height);

  // Graticule grid every 30 deg
  ctx.strokeStyle = "rgba(56, 189, 248, 0.14)";
  ctx.lineWidth = 1;
  for (let lon = -150; lon <= 150; lon += 30) {
    const x = ((lon + 180) / 360) * canvas.width;
    ctx.beginPath();
    ctx.moveTo(x, 0);
    ctx.lineTo(x, canvas.height);
    ctx.stroke();
  }
  for (let lat = -60; lat <= 60; lat += 30) {
    const y = ((90 - lat) / 180) * canvas.height;
    ctx.beginPath();
    ctx.moveTo(0, y);
    ctx.lineTo(canvas.width, y);
    ctx.stroke();
  }

  // Equator highlight
  ctx.strokeStyle = "rgba(56, 189, 248, 0.28)";
  ctx.beginPath();
  ctx.moveTo(0, canvas.height / 2);
  ctx.lineTo(canvas.width, canvas.height / 2);
  ctx.stroke();

  const lonToX = (lon: number) => ((lon + 180) / 360) * canvas.width;
  const latToY = (lat: number) => ((90 - lat) / 180) * canvas.height;

  const traceRing = (ring: number[][]) => {
    if (ring.length < 2) return;
    ctx.moveTo(lonToX(ring[0][0]), latToY(ring[0][1]));
    for (let i = 1; i < ring.length; i++) {
      const prevLon = ring[i - 1][0];
      const currLon = ring[i][0];
      // Avoid horizontal wrap artifacts across +/-180 deg antimeridian
      if (Math.abs(currLon - prevLon) > 180) {
        ctx.moveTo(lonToX(currLon), latToY(ring[i][1]));
      } else {
        ctx.lineTo(lonToX(currLon), latToY(ring[i][1]));
      }
    }
  };

  for (const feat of countries) {
    const isHit =
      Boolean(highlightedCountry) && feat.properties?.name === highlightedCountry;
    const polys =
      feat.geometry.type === "Polygon"
        ? [feat.geometry.coordinates as number[][][]]
        : (feat.geometry.coordinates as number[][][][]);

    for (const poly of polys) {
      ctx.beginPath();
      for (const ring of poly) {
        traceRing(ring);
      }
      ctx.fillStyle = isHit ? "rgba(251, 191, 36, 0.42)" : "#173c2e";
      ctx.fill();
      ctx.strokeStyle = isHit ? "#fbbf24" : "rgba(52, 211, 153, 0.45)";
      ctx.lineWidth = isHit ? 2.2 : 1.0;
      ctx.stroke();
    }
  }

  const texture = new THREE.CanvasTexture(canvas);
  texture.colorSpace = THREE.SRGBColorSpace;
  texture.needsUpdate = true;
  return texture;
}

function buildCountryBorderSegments(countries: CountryFeature[]): THREE.BufferGeometry {
  const vertices: number[] = [];
  for (const feat of countries) {
    const polys =
      feat.geometry.type === "Polygon"
        ? [feat.geometry.coordinates as number[][][]]
        : (feat.geometry.coordinates as number[][][][]);
    for (const poly of polys) {
      for (const ring of poly) {
        for (let i = 1; i < ring.length; i++) {
          const [lon0, lat0] = ring[i - 1];
          const [lon1, lat1] = ring[i];
          if (Math.abs(lon1 - lon0) > 180) continue;
          const p0 = latLonToEarthLocal(lat0, lon0, 1.003);
          const p1 = latLonToEarthLocal(lat1, lon1, 1.003);
          vertices.push(p0.x, p0.y, p0.z, p1.x, p1.y, p1.z);
        }
      }
    }
  }
  const geo = new THREE.BufferGeometry();
  geo.setAttribute("position", new THREE.Float32BufferAttribute(vertices, 3));
  return geo;
}

function formatLatLon(latDeg: number, lonDeg: number): string {
  const ns = latDeg >= 0 ? "N" : "S";
  const ew = lonDeg >= 0 ? "E" : "W";
  return `${Math.abs(latDeg).toFixed(2)}° ${ns}, ${Math.abs(lonDeg).toFixed(2)}° ${ew}`;
}

function projectFallback(
  pt: THREE.Vector3,
  yaw: number,
  pitch: number,
  width: number,
  height: number
): { x: number; y: number; z: number } {
  const cy = Math.cos(yaw);
  const sy = Math.sin(yaw);
  const cp = Math.cos(pitch);
  const sp = Math.sin(pitch);

  const x1 = pt.x * cy - pt.z * sy;
  const z1 = pt.x * sy + pt.z * cy;
  const y2 = pt.y * cp - z1 * sp;
  const z2 = pt.y * sp + z1 * cp;

  const r = Math.min(width, height) * 0.34;
  return {
    x: width / 2 + x1 * r,
    y: height / 2 - y2 * r,
    z: z2,
  };
}

export function OrbitGlobe3D({
  geometry,
  nameA,
  nameB,
}: {
  geometry: EventGeometryOut;
  nameA: string;
  nameB: string;
}) {
  const mountRef = useRef<HTMLDivElement | null>(null);
  const fallbackCanvasRef = useRef<HTMLCanvasElement | null>(null);
  const earthGroupRef = useRef<THREE.Group | null>(null);
  const satAMeshRef = useRef<THREE.Mesh | null>(null);
  const satBMeshRef = useRef<THREE.Mesh | null>(null);
  const resetViewRef = useRef<(() => void) | null>(null);

  const maxIdx = Math.max(0, geometry.window_trajectory_a_km.length - 1);
  const tcaIdx = Math.floor(maxIdx / 2);
  const [sampleIdx, setSampleIdx] = useState<number>(tcaIdx);
  const [isPlaying, setIsPlaying] = useState<boolean>(false);
  const [webglMode, setWebglMode] = useState<"webgl" | "canvas2d">("webgl");
  const [fallbackRot, setFallbackRot] = useState<{ yaw: number; pitch: number }>({
    yaw: 0.7,
    pitch: 0.45,
  });

  const countries = useMemo(() => loadCountryFeatures(), []);
  const pathA = useMemo(
    () => geometry.orbit_path_a_km.map(toSceneVec),
    [geometry.orbit_path_a_km]
  );
  const pathB = useMemo(
    () => geometry.orbit_path_b_km.map(toSceneVec),
    [geometry.orbit_path_b_km]
  );
  const tcaPosA = useMemo(
    () => toSceneVec(geometry.tca_position_a_km),
    [geometry.tca_position_a_km]
  );
  const tcaNadir = useMemo(
    () => toSceneVec(geometry.surface_nadir_a_km),
    [geometry.surface_nadir_a_km]
  );

  const posA = useMemo(() => {
    const raw = geometry.window_trajectory_a_km[sampleIdx] || geometry.tca_position_a_km;
    return toSceneVec(raw);
  }, [geometry.window_trajectory_a_km, geometry.tca_position_a_km, sampleIdx]);

  const posB = useMemo(() => {
    const raw = geometry.window_trajectory_b_km[sampleIdx] || geometry.tca_position_b_km;
    return toSceneVec(raw);
  }, [geometry.window_trajectory_b_km, geometry.tca_position_b_km, sampleIdx]);

  const activePoint = geometry.separation_series[sampleIdx];
  const activeGeo = geometry.window_geodetic_a[sampleIdx] || geometry.tca_geodetic;
  const activeGmst =
    geometry.window_gmst_rad[sampleIdx] ?? geometry.gmst_rad_at_tca ?? 0;

  useEffect(() => {
    if (!isPlaying || maxIdx <= 0) return;
    const timer = window.setInterval(() => {
      setSampleIdx((prev) => (prev >= maxIdx ? 0 : prev + 1));
    }, 90);
    return () => window.clearInterval(timer);
  }, [isPlaying, maxIdx]);

  useEffect(() => {
    const container = mountRef.current;
    if (!container) return;

    let renderer: THREE.WebGLRenderer;
    try {
      renderer = new THREE.WebGLRenderer({ antialias: true, alpha: false });
    } catch {
      setWebglMode("canvas2d");
      return;
    }

    const width = Math.max(container.clientWidth, 320);
    const height = Math.max(container.clientHeight, 380);
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    renderer.setSize(width, height);
    renderer.setClearColor(0x04070e, 1);

    container.innerHTML = "";
    container.appendChild(renderer.domElement);

    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(45, width / height, 0.1, 100);

    const tcaDir = tcaPosA.clone().normalize();
    const defaultCamPos =
      tcaDir.lengthSq() > 0.1
        ? tcaDir.clone().multiplyScalar(2.65).add(new THREE.Vector3(0.35, 0.65, 0.35))
        : new THREE.Vector3(2.2, 1.5, 2.4);
    camera.position.copy(defaultCamPos);

    const controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = true;
    controls.dampingFactor = 0.08;
    controls.enablePan = false;
    controls.minDistance = 1.3;
    controls.maxDistance = 8.0;

    resetViewRef.current = () => {
      camera.position.copy(defaultCamPos);
      controls.target.set(0, 0, 0);
      controls.update();
    };

    scene.add(new THREE.AmbientLight(0xe2e8f0, 0.95));
    const dirLight = new THREE.DirectionalLight(0xffffff, 1.25);
    dirLight.position.set(5, 3, 4);
    scene.add(dirLight);

    // Starfield
    const starPositions = new Float32Array(1200 * 3);
    for (let i = 0; i < 1200; i++) {
      const r = 20 + (i % 15);
      const theta = (i * 2.399963) % (Math.PI * 2);
      const phi = Math.acos(1 - (2 * (i + 0.5)) / 1200);
      starPositions[i * 3] = r * Math.sin(phi) * Math.cos(theta);
      starPositions[i * 3 + 1] = r * Math.cos(phi);
      starPositions[i * 3 + 2] = r * Math.sin(phi) * Math.sin(theta);
    }
    const starGeo = new THREE.BufferGeometry();
    starGeo.setAttribute("position", new THREE.BufferAttribute(starPositions, 3));
    scene.add(
      new THREE.Points(
        starGeo,
        new THREE.PointsMaterial({ color: 0x94a3b8, size: 0.07, sizeAttenuation: true })
      )
    );

    // Rotating Earth Group (ECEF aligned to TEME via rotation.y = gmst_rad)
    const earthGroup = new THREE.Group();
    earthGroup.rotation.y = activeGmst;
    scene.add(earthGroup);
    earthGroupRef.current = earthGroup;

    const earthTex = buildEarthTexture(countries, geometry.tca_geodetic?.country_name || null);
    const earthMesh = new THREE.Mesh(
      new THREE.SphereGeometry(1, 64, 48),
      new THREE.MeshStandardMaterial({
        map: earthTex,
        roughness: 0.85,
        metalness: 0.08,
      })
    );
    earthGroup.add(earthMesh);

    const bordersGeo = buildCountryBorderSegments(countries);
    earthGroup.add(
      new THREE.LineSegments(
        bordersGeo,
        new THREE.LineBasicMaterial({ color: 0x34d399, transparent: true, opacity: 0.32 })
      )
    );

    // TCA Sub-Satellite Surface Pin (in ECEF inside earthGroup)
    if (geometry.tca_geodetic) {
      const surfacePinPos = latLonToEarthLocal(
        geometry.tca_geodetic.lat_deg,
        geometry.tca_geodetic.lon_deg,
        1.008
      );
      const pinMesh = new THREE.Mesh(
        new THREE.SphereGeometry(0.022, 16, 16),
        new THREE.MeshBasicMaterial({ color: 0xf59e0b })
      );
      pinMesh.position.copy(surfacePinPos);
      earthGroup.add(pinMesh);
    }

    // Orbit lines (in TEME inertial space)
    if (pathA.length >= 2) {
      scene.add(
        new THREE.Line(
          new THREE.BufferGeometry().setFromPoints(pathA),
          new THREE.LineBasicMaterial({ color: 0x38bdf8, transparent: true, opacity: 0.88 })
        )
      );
    }
    if (pathB.length >= 2) {
      scene.add(
        new THREE.Line(
          new THREE.BufferGeometry().setFromPoints(pathB),
          new THREE.LineBasicMaterial({ color: 0xfb7185, transparent: true, opacity: 0.88 })
        )
      );
    }

    // TCA orbital beacon + vertical nadir drop-line straight to the ground point
    const tcaMarker = new THREE.Mesh(
      new THREE.SphereGeometry(0.032, 16, 16),
      new THREE.MeshBasicMaterial({ color: 0xfbbf24 })
    );
    tcaMarker.position.copy(tcaPosA);
    scene.add(tcaMarker);

    const dropLineGeo = new THREE.BufferGeometry().setFromPoints([tcaPosA, tcaNadir]);
    scene.add(
      new THREE.Line(
        dropLineGeo,
        new THREE.LineBasicMaterial({ color: 0xfbbf24, transparent: true, opacity: 0.75 })
      )
    );

    // Satellite A & B markers
    const satAMesh = new THREE.Mesh(
      new THREE.SphereGeometry(0.025, 16, 16),
      new THREE.MeshBasicMaterial({ color: 0x38bdf8 })
    );
    satAMesh.position.copy(posA);
    scene.add(satAMesh);
    satAMeshRef.current = satAMesh;

    const satBMesh = new THREE.Mesh(
      new THREE.SphereGeometry(0.025, 16, 16),
      new THREE.MeshBasicMaterial({ color: 0xfb7185 })
    );
    satBMesh.position.copy(posB);
    scene.add(satBMesh);
    satBMeshRef.current = satBMesh;

    const resizeObserver = new ResizeObserver(() => {
      if (!container) return;
      const w = Math.max(container.clientWidth, 320);
      const h = Math.max(container.clientHeight, 380);
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
      renderer.setSize(w, h);
    });
    resizeObserver.observe(container);

    let rafId = 0;
    const animate = () => {
      rafId = window.requestAnimationFrame(animate);
      controls.update();
      renderer.render(scene, camera);
    };
    animate();

    return () => {
      window.cancelAnimationFrame(rafId);
      resizeObserver.disconnect();
      controls.dispose();
      earthTex.dispose();
      bordersGeo.dispose();
      renderer.dispose();
      earthGroupRef.current = null;
      satAMeshRef.current = null;
      satBMeshRef.current = null;
      if (renderer.domElement.parentNode === container) {
        container.removeChild(renderer.domElement);
      }
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [countries, pathA, pathB, tcaPosA, tcaNadir, geometry.tca_geodetic]);

  // Smoothly update satellite positions and Earth rotation while scrubbing
  useEffect(() => {
    if (satAMeshRef.current) satAMeshRef.current.position.copy(posA);
    if (satBMeshRef.current) satBMeshRef.current.position.copy(posB);
    if (earthGroupRef.current) earthGroupRef.current.rotation.y = activeGmst;
  }, [posA, posB, activeGmst]);

  // 2D Canvas projection fallback (draws real coastlines too)
  useEffect(() => {
    if (webglMode !== "canvas2d") return;
    const canvas = fallbackCanvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const w = canvas.width;
    const h = canvas.height;
    ctx.fillStyle = "#04070E";
    ctx.fillRect(0, 0, w, h);

    const earthR = Math.min(w, h) * 0.34;
    ctx.beginPath();
    ctx.arc(w / 2, h / 2, earthR, 0, Math.PI * 2);
    ctx.fillStyle = "#061529";
    ctx.fill();
    ctx.strokeStyle = "#2563eb";
    ctx.lineWidth = 1.5;
    ctx.stroke();

    // Coastlines on front hemisphere
    ctx.strokeStyle = "rgba(52, 211, 153, 0.5)";
    ctx.lineWidth = 1;
    const rotY = activeGmst;
    for (const feat of countries) {
      const polys =
        feat.geometry.type === "Polygon"
          ? [feat.geometry.coordinates as number[][][]]
          : (feat.geometry.coordinates as number[][][][]);
      for (const poly of polys) {
        for (const ring of poly) {
          ctx.beginPath();
          let started = false;
          for (const [lon, lat] of ring) {
            const pLocal = latLonToEarthLocal(lat, lon, 1.0);
            const pTeme = pLocal.clone().applyAxisAngle(new THREE.Vector3(0, 1, 0), rotY);
            const proj = projectFallback(pTeme, fallbackRot.yaw, fallbackRot.pitch, w, h);
            if (proj.z >= -0.05) {
              if (!started) {
                ctx.moveTo(proj.x, proj.y);
                started = true;
              } else {
                ctx.lineTo(proj.x, proj.y);
              }
            } else {
              started = false;
            }
          }
          ctx.stroke();
        }
      }
    }

    const drawOrbit = (pts: THREE.Vector3[], color: string) => {
      if (pts.length < 2) return;
      ctx.beginPath();
      pts.forEach((p, i) => {
        const proj = projectFallback(p, fallbackRot.yaw, fallbackRot.pitch, w, h);
        if (i === 0) ctx.moveTo(proj.x, proj.y);
        else ctx.lineTo(proj.x, proj.y);
      });
      ctx.strokeStyle = color;
      ctx.lineWidth = 1.6;
      ctx.stroke();
    };
    drawOrbit(pathA, "#38bdf8");
    drawOrbit(pathB, "#fb7185");

    const drawDot = (p: THREE.Vector3, color: string, r: number) => {
      const proj = projectFallback(p, fallbackRot.yaw, fallbackRot.pitch, w, h);
      ctx.beginPath();
      ctx.arc(proj.x, proj.y, r, 0, Math.PI * 2);
      ctx.fillStyle = color;
      ctx.fill();
    };
    drawDot(tcaNadir, "#f59e0b", 4);
    drawDot(tcaPosA, "#fbbf24", 5.5);
    drawDot(posA, "#38bdf8", 4.5);
    drawDot(posB, "#fb7185", 4.5);
  }, [webglMode, fallbackRot, countries, activeGmst, pathA, pathB, tcaNadir, tcaPosA, posA, posB]);

  return (
    <div className="bg-panel border border-slate-800 rounded-xl overflow-hidden flex flex-col">
      <div className="px-4 py-3 border-b border-slate-800 flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="text-sm font-semibold text-white">3D Earth &amp; Encounter Globe</h3>
          <p className="text-xs text-slate-400">
            Real continents aligned via GMST. Drag to rotate, scroll to zoom.
          </p>
        </div>
        <div className="flex items-center gap-3 text-xs font-mono">
          <span className="flex items-center gap-1.5 text-sky-300">
            <span className="h-2.5 w-2.5 rounded-full bg-sky-400 inline-block" />
            {nameA}
          </span>
          <span className="flex items-center gap-1.5 text-rose-300">
            <span className="h-2.5 w-2.5 rounded-full bg-rose-400 inline-block" />
            {nameB}
          </span>
          <span className="flex items-center gap-1.5 text-amber-300">
            <span className="h-2.5 w-2.5 rounded-full bg-amber-400 inline-block" />
            TCA
          </span>
        </div>
      </div>

      {/* Live Overhead Country / Ocean Banner */}
      <div className="px-4 py-2 bg-slate-950/80 border-b border-slate-800 flex flex-wrap items-center justify-between gap-2 text-xs">
        <div className="flex items-center gap-2">
          <MapPin className="h-3.5 w-3.5 text-amber-400 shrink-0" />
          <span className="text-slate-400">Sub-Satellite Location:</span>
          <span className="font-semibold text-amber-300">
            {activeGeo?.region_label || "Computing..."}
          </span>
        </div>
        {activeGeo && (
          <span className="font-mono text-slate-300">
            {formatLatLon(activeGeo.lat_deg, activeGeo.lon_deg)} • Alt{" "}
            {activeGeo.alt_km.toFixed(1)} km
          </span>
        )}
      </div>

      <div className="h-[380px] w-full bg-[#04070E] relative">
        {webglMode === "webgl" ? (
          <div ref={mountRef} className="w-full h-full cursor-grab active:cursor-grabbing" />
        ) : (
          <canvas
            ref={fallbackCanvasRef}
            width={640}
            height={380}
            onMouseMove={(e) => {
              if (e.buttons === 1) {
                setFallbackRot((r) => ({
                  yaw: r.yaw + e.movementX * 0.01,
                  pitch: Math.max(-1.4, Math.min(1.4, r.pitch + e.movementY * 0.01)),
                }));
              }
            }}
            className="w-full h-full cursor-grab active:cursor-grabbing"
          />
        )}

        <div className="absolute top-3 right-3 flex items-center gap-1.5">
          <button
            type="button"
            onClick={() => setIsPlaying((p) => !p)}
            className="px-2.5 py-1 rounded bg-slate-900/85 hover:bg-slate-800 border border-slate-700 text-xs text-slate-200 flex items-center gap-1"
          >
            {isPlaying ? <Pause className="h-3 w-3" /> : <Play className="h-3 w-3" />}
            {isPlaying ? "Pause" : "Animate"}
          </button>
          <button
            type="button"
            onClick={() => resetViewRef.current?.()}
            className="px-2 py-1 rounded bg-slate-900/85 hover:bg-slate-800 border border-slate-700 text-xs text-slate-200 flex items-center gap-1"
            title="Reset Camera"
          >
            <RotateCcw className="h-3 w-3" />
          </button>
        </div>
      </div>

      {/* Time Scrubber */}
      <div className="px-4 py-3 border-t border-slate-800 bg-slate-950/60 space-y-2">
        <div className="flex items-center justify-between text-xs font-mono">
          <span className="text-slate-400">
            Encounter Window Scrubber (TCA{" "}
            {activePoint
              ? `${activePoint.offset_seconds >= 0 ? "+" : ""}${activePoint.offset_seconds.toFixed(0)}s`
              : "0s"}
            )
          </span>
          <span className="text-sky-300">
            Separation: {activePoint ? `${activePoint.distance_km.toFixed(2)} km` : "—"}
          </span>
        </div>
        <input
          type="range"
          min={0}
          max={maxIdx}
          value={sampleIdx}
          onChange={(e) => {
            setIsPlaying(false);
            setSampleIdx(Number(e.target.value));
          }}
          className="w-full accent-sky-400 cursor-pointer"
        />
        <div className="flex justify-between text-[11px] font-mono text-slate-500">
          <span>TCA -15m</span>
          <button
            type="button"
            onClick={() => {
              setIsPlaying(false);
              setSampleIdx(tcaIdx);
            }}
            className="text-amber-300 hover:text-amber-200 underline"
          >
            Jump to TCA (0s)
          </button>
          <span>TCA +15m</span>
        </div>
      </div>
    </div>
  );
}
