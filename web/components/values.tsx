"use client";
import type { Json } from "@/lib/api";
import { clock, num, pretty, wall } from "@/lib/format";
import { type Part, kindOf } from "@/lib/sensors";
import { recorderNames } from "./recorder";
import { brokenNow } from "./recording";
import type { Pin } from "./scheme";

export type Row = Pin & { alarm?: Json; lo: number | null; hi: number | null; v: number | null; note: string };

/** What the machine page knows, told sensor by sensor. */
export function rowsOf(d: Json, faultNames: Record<string, string>): Row[] {
  const bad = brokenNow(d), alarms = new Map<string, Json>();
  for (const a of d.rows) for (const r of a.reasons) if (!alarms.has(r.sensor)) alarms.set(r.sensor, a);
  const names: string[] = [...d.names, ...(alarms.has(recorderNames.SHARE) ? [recorderNames.SHARE] : [])];
  const rows = names.map((n): Row => {
    const c = d.cfg.sensors[n] ?? { limits: {}, unit: "%", kind: "value" }, share = n === recorderNames.SHARE, v = d.latest[n] ?? null, a = alarms.get(n), label = share ? "Loaded time" : pretty(n, c.unit), part = share ? "body" as Part : kindOf(n, c.unit, c.kind).part;
    const pairs = Object.values(c.limits ?? {}) as (number | null)[][], lows = pairs.map((p) => p[0]).filter((x) => x !== null) as number[], highs = pairs.map((p) => p[1]).filter((x) => x !== null) as number[];
    const base = { name: n, label, part, v, lo: lows.length ? Math.min(...lows) : null, hi: highs.length ? Math.max(...highs) : null, value: v === null ? "" : c.kind === "switch" ? (v > 0.5 ? "On" : "Off") : `${num(v)}${c.unit ? ` ${c.unit}` : ""}` };
    if (a) { const p = a.parts.find((x: Json) => x.sensor === n); return { ...base, tone: "red", alarm: a, note: share ? "Loaded too much" : wall(a.end) < d.strip.end - 300_000 ? `Was too ${p?.side === "below" ? "low" : "high"} until ${clock(wall(a.end))}` : `Too ${p?.side === "below" ? "low" : "high"}` }; }
    if (bad.has(n)) { const f = d.faults.find((x: Json) => x.sensor === n || x.sensor === recorderNames.ALL), gone = f?.type === "missing"; return { ...base, v: gone ? null : base.v, value: gone ? "" : base.value, tone: "violet", note: f ? faultNames[f.type] : "Not trusted" }; }
    return { ...base, tone: "", note: "" };
  });
  return rows.sort((a, b) => rank(a) - rank(b));
}
const rank = (p: Pin) => (p.tone === "red" ? 0 : p.tone ? 1 : 2);

/** Every sensor with its limits as a scale, so a value near the edge stands out without reading a number. */
export function Values({ rows, now, pick }: { rows: Row[]; now?: string; pick: (n: string) => void }) {
  return (
    <div className="values"><p className="v-head"><span>Sensor</span><span>Between limits</span><span className="n">Now</span></p>
      <ul>{rows.map((r) => <li key={r.name}><button type="button" aria-pressed={r.name === now} className={r.tone} onClick={() => pick(r.name)}><span title={r.name}>{r.label}{r.note && <small>{r.note}</small>}</span><Scale v={r.v} lo={r.lo} hi={r.hi} /><b>{r.value || "none"}</b></button></li>)}</ul></div>
  );
}

export function Scale({ v, lo, hi }: { v: number | null; lo: number | null; hi: number | null }) {
  if (lo === null && hi === null) return <span className="scale none" />;
  const pool = [lo, hi, v].filter((x) => x !== null) as number[], a = Math.min(...pool), b = Math.max(...pool), pad = (b - a) * 0.16 || Math.abs(b) * 0.1 || 1, at = (x: number) => (100 * (x - a + pad)) / (b - a + 2 * pad);
  return <span className="scale" title={`${lo === null ? "No low limit" : `Low limit ${num(lo)}`}, ${hi === null ? "no high limit" : `high limit ${num(hi)}`}`}><i className="ok" style={{ left: lo === null ? 0 : `${at(lo)}%`, right: hi === null ? 0 : `${100 - at(hi)}%` }} />{v !== null && <i className="at" style={{ left: `${at(v)}%` }} />}</span>;
}
