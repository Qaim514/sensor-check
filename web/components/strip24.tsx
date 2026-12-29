"use client";
import type { Json } from "@/lib/api";
import { many } from "@/lib/format";

/** The last 24 hours of one machine: how much it worked in each hour, and when something was wrong. */
export function Strip24({ from, to, d }: { from: number; to: number; d?: Json }) {
  const X = (t: number) => Math.max(0, Math.min(240, (240 * (t - from)) / (to - from))), H = 3_600_000;
  const hours: number[][] = d?.hours ?? [], alarms: number[][] = d?.alarms ?? [], faults: number[][] = d?.faults ?? [];
  const known = hours.reduce((n, h) => n + (h[1] ?? 0), 0), loaded = hours.reduce((n, h) => n + (h[2] ?? 0), 0);
  const text = hours.length ? `Last 24 hours: loaded ${known ? Math.round((100 * loaded) / known) : 0}% of the time, ${many(alarms.length, "alarm")}, ${many(faults.length, "sensor problem")}` : "No readings in the last 24 hours";
  return (
    <figure title={text}>
      <svg className="strip24" viewBox="0 0 240 44" preserveAspectRatio="none" role="img" aria-label={text}>
        <rect x="0" y="8" width="240" height="28" fill="var(--off)" />
        {hours.map(([t, k, l, off]) => {
          const x = X(t), w = Math.max(0, X(t + H) - x - 1), on = Math.max(0, k - off) / 3600, full = l / 3600;
          return <g key={t}><rect x={x} y={36 - 28 * on} width={w} height={28 * on} fill="var(--idle)" /><rect x={x} y={36 - 28 * full} width={w} height={28 * full} fill="var(--loaded)" /></g>;
        })}
        {alarms.map(([a, b], i) => <rect key={i} x={X(a)} y="0" width={Math.max(2, X(b) - X(a))} height="6" fill="var(--alarm)" />)}
        {faults.map(([a, b], i) => <rect key={i} x={X(a)} y="38" width={Math.max(2, X(b) - X(a))} height="6" fill="var(--doubt)" />)}
      </svg>
    </figure>
  );
}
