"use client";
import { type PointerEvent as Point, type ReactNode, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { clock, day, lasts, many, num, pretty, said, span, stamp, stateName } from "@/lib/format";
import { Icon } from "./icons";

export type Mark = { s: string; a: number; b: number; x: string; k?: string };
export type Strip = { start: number; end: number; learn0: number; learn: number; rows: string[]; share: boolean; faults: Mark[]; alarms: Mark[] };
export type Focus = { s: string; a: number; b: number } | null;
type Line = [number[], (number | null)[]];
export type Series = { good: Line; bad: Line; hi: Line | null; lo: Line | null; states: [number, number, string][] | null; range?: [number, number] };
type Window = [number, number];

const SHARE = "Loaded share of each hour", ALL = "All sensors", MOST = 8;
const MIN = 60_000, STEPS = [1, 2, 5, 10, 15, 30, 60, 120, 180, 360, 720, 1440, 2880, 10_080, 20_160, 43_200, 86_400, 172_800, 525_600].map((m) => m * MIN);
/** The numbers left of a chart and the limits right of it have a fixed width, so every chart starts and ends on the same line. */
export const LEFT = 52, RIGHT = 58;

/* ---------------------------------------------------------------- drawing */

type Ink = Record<"grid" | "line" | "soft" | "ink" | "trace" | "alarm" | "doubt" | "limit" | "learn" | "panel" | "off" | "idle" | "loaded" | "words", string>;
function inks(): Ink {
  const s = getComputedStyle(document.documentElement), v = (n: string) => s.getPropertyValue(n).trim();
  return { grid: v("--grid"), line: v("--line"), soft: v("--soft"), ink: v("--ink"), trace: v("--trace"), alarm: v("--alarm-fill"), doubt: v("--doubt"), limit: v("--limit"), learn: v("--raise"), panel: v("--panel"), off: v("--off"), idle: v("--idle"), loaded: v("--loaded"), words: v("--words") };
}

function sharp(c: HTMLCanvasElement) {
  const w = c.clientWidth, h = c.clientHeight, r = devicePixelRatio || 1;
  if (!w || !h) return null;
  if (c.width !== Math.round(w * r) || c.height !== Math.round(h * r)) { c.width = Math.round(w * r); c.height = Math.round(h * r); }
  const x = c.getContext("2d")!;
  x.setTransform(r, 0, 0, r, 0, 0);
  x.clearRect(0, 0, w, h);
  return { x, w, h };
}

/** The last point at or before a time. */
function at(x: number[], t: number) {
  let lo = 0, hi = x.length - 1;
  if (hi < 0 || t < x[0]) return -1;
  while (lo < hi) { const m = (lo + hi + 1) >> 1; if (x[m] <= t) lo = m; else hi = m - 1; }
  return lo;
}

function valueAt(s: Series | undefined, t: number, near: number): { v: number; bad: boolean } | null {
  if (!s) return null;
  let best: { v: number; bad: boolean; d: number } | null = null;
  for (const [set, bad] of [[s.good, false], [s.bad, true]] as const) {
    const i = at(set[0], t);
    for (const j of [i, i + 1]) {
      const v = set[1][j];
      if (v === null || v === undefined) continue;
      const d = Math.abs(set[0][j] - t);
      if (d <= near && (!best || d < best.d)) best = { v, bad, d };
    }
  }
  return best;
}

function trace(x: CanvasRenderingContext2D, set: Line, X: (t: number) => number, Y: (v: number) => number, color: string, width: number, dash: number[] = []) {
  x.beginPath();
  let up = true;
  for (let i = 0; i < set[0].length; i++) {
    const v = set[1][i];
    if (v === null) { up = true; continue; }
    if (up) x.moveTo(X(set[0][i]), Y(v)); else x.lineTo(X(set[0][i]), Y(v));
    up = false;
  }
  x.strokeStyle = color; x.lineWidth = width; x.lineJoin = "round"; x.setLineDash(dash); x.stroke(); x.setLineDash([]);
}

type Look = { win: Window; faults: Mark[]; alarms: Mark[]; learn: Window; step: number; onoff: boolean };

function lane(c: HTMLCanvasElement, s: Series | undefined, { win, faults, alarms, learn, step, onoff }: Look, ink: Ink) {
  const d = sharp(c);
  if (!d) return;
  const { x, w: all, h } = d, w = all - LEFT - RIGHT, [a, b] = win, X = (t: number) => LEFT + ((t - a) / (b - a)) * w, right = LEFT + w;
  const inside = (f: () => void) => { x.save(); x.beginPath(); x.rect(LEFT, 0, w, h); x.clip(); f(); x.restore(); };
  const on = (m: Mark) => m.b >= a && m.a <= b, box = (m: Mark): [number, number] => { const p = Math.max(LEFT, X(m.a)); return [p, Math.max(2, Math.min(right, X(m.b)) - p)]; };
  inside(() => {
    if (learn[1] > learn[0]) { x.fillStyle = ink.learn; x.fillRect(X(learn[0]), 0, X(learn[1]) - X(learn[0]), h); }
    x.fillStyle = ink.grid;
    for (let t = Math.ceil(a / step) * step; t < b; t += step) x.fillRect(Math.round(X(t)), 0, 1, h);
    for (const m of alarms) if (on(m)) { const [p, n] = box(m); x.fillStyle = ink.alarm; x.globalAlpha = 0.16; x.fillRect(p, 0, n, h); x.globalAlpha = 1; x.fillRect(p, 0, n, 3); }
    for (const m of faults) if (on(m)) {
      const [p, n] = box(m);
      x.save(); x.beginPath(); x.rect(p, 0, n, h); x.clip(); x.strokeStyle = ink.doubt; x.globalAlpha = 0.3; x.lineWidth = 1; x.beginPath();
      for (let i = Math.floor((p - h) / 6) * 6; i < p + n; i += 6) { x.moveTo(i, h); x.lineTo(i + h, 0); }
      x.stroke(); x.restore(); x.fillStyle = ink.doubt; x.fillRect(p, 0, n, 3);
    }
  });
  x.font = `12px ${ink.words}`; x.textBaseline = "middle";
  if (!s) return;
  if (!s.range) { x.fillStyle = ink.soft; x.fillText(s.good[0].length || s.bad[0].length ? "Only faulty readings in this period" : "No readings in this period", LEFT + 10, h / 2); return; }
  const [r0, r1] = onoff ? [-0.15, 1.15] : s.range, top = 7, foot = 7, Y = (v: number) => Math.max(-9, Math.min(h + 9, top + (1 - (v - r0) / (r1 - r0)) * (h - top - foot)));
  // round numbers on the scale
  const marks: [string, number][] = [];
  if (onoff) marks.push(["On", Y(1)], ["Off", Y(0)]);
  else {
    const raw = (r1 - r0) / Math.max(1.6, h / 38), p = 10 ** Math.floor(Math.log10(raw)), nice = [1, 2, 2.5, 5, 10].map((n) => n * p).find((n) => n >= raw)!;
    for (let v = Math.ceil(r0 / nice) * nice; v <= r1; v += nice) { const y = Y(v); if (y > 5 && y < h - 5) marks.push([Math.abs(v) < nice / 1e6 ? "0" : (+v.toPrecision(6)).toLocaleString("en", { maximumFractionDigits: 6 }), y]); }
  }
  x.textAlign = "right";
  for (const [text, y] of marks) { x.fillStyle = ink.grid; x.fillRect(LEFT, Math.round(y), w, 1); x.fillStyle = ink.soft; x.fillText(text, LEFT - 8, y); }
  x.textAlign = "left";
  inside(() => {
    for (const set of [s.hi, s.lo]) if (set) trace(x, set, X, Y, ink.limit, 1, [5, 4]);
    trace(x, s.good, X, Y, ink.trace, 1.3);
    const red = alarms.filter(on);
    if (red.length) { x.save(); x.beginPath(); for (const m of red) { const [p, n] = box(m); x.rect(p, 0, n, h); } x.clip(); trace(x, s.good, X, Y, ink.alarm, 1.8); x.restore(); }
    if (s.bad[0].length) {
      trace(x, s.bad, X, Y, ink.doubt, 1.6);
      if (s.bad[0].length < 300) { x.fillStyle = ink.doubt; s.bad[0].forEach((t, i) => { const v = s.bad[1][i]; if (v !== null) x.fillRect(X(t) - 1.5, Y(v) - 1.5, 3, 3); }); }
    }
  });
  // the limits that hold at the right edge get their number beside the chart
  const taken: number[] = [];
  for (const [set, name] of [[s.hi, "max"], [s.lo, "min"]] as const) {
    const last = set && [...set[1]].reverse().find((v) => v !== null);
    if (last === null || last === undefined) continue;
    const y = Math.max(8, Math.min(h - 8, Y(last)));
    if (taken.some((t) => Math.abs(t - y) < 13)) continue;
    taken.push(y); x.fillStyle = ink.limit; x.fillText(`${name} ${num(last)}`, right + 6, y);
  }
  x.fillStyle = ink.line; x.fillRect(LEFT, 0, 1, h); x.fillRect(right - 1, 0, 1, h); x.fillRect(LEFT, h - 1, w, 1);
}

function stateBand(c: HTMLCanvasElement, states: [number, number, string][] | null, win: Window, ink: Ink) {
  const d = sharp(c);
  if (!d) return;
  const { x, w: all, h } = d, w = all - LEFT - RIGHT, X = (t: number) => LEFT + Math.max(0, Math.min(1, (t - win[0]) / (win[1] - win[0]))) * w;
  const shade: Record<string, string> = { off: ink.off, idle: ink.idle, loaded: ink.loaded, running: ink.loaded, unknown: ink.panel };
  if (!states) { x.fillStyle = ink.soft; x.font = `12px ${ink.words}`; x.textBaseline = "middle"; x.fillText("Zoom in to see when the machine was off, idle or loaded", LEFT, h / 2); return; }
  states.forEach(([a, b, s], i) => { x.fillStyle = shade[s] ?? (s.length % 2 ? ink.idle : ink.loaded); x.fillRect(X(a), 0, Math.max(1, X(states[i + 1]?.[0] ?? b) - X(a)), h); });
}

function small(c: HTMLCanvasElement, s: Series | undefined, full: Window, strip: Strip, ink: Ink) {
  const d = sharp(c);
  if (!d) return;
  const { x, w, h } = d, X = (t: number) => ((t - full[0]) / (full[1] - full[0])) * w;
  if (strip.learn > strip.learn0) { x.fillStyle = ink.learn; x.fillRect(X(strip.learn0), 0, X(strip.learn) - X(strip.learn0), h); }
  if (s?.range) { const [a, b] = s.range; trace(x, s.good, X, (v) => 9 + (1 - (v - a) / (b - a)) * (h - 15), ink.trace, 0.8); }
  for (const [list, color] of [[strip.faults, ink.doubt], [strip.alarms, ink.alarm]] as const) { x.fillStyle = color; for (const m of list) { const p = X(Math.max(m.a, full[0])); x.fillRect(p, 0, Math.max(2, X(m.b) - p), 5); } }
}

/* ---------------------------------------------------------------- the chart */

type Props = {
  strip: Strip; api: string; units: Record<string, string>; kinds?: Record<string, string>; latest?: Record<string, number | null>; focus?: Focus; want?: { s: string } | null; lanes?: string[]; first?: string | null; begin?: Window; fresh?: unknown; exact?: boolean; old?: boolean;
  tools?: ReactNode; bare?: boolean; tall?: number; fixed?: Record<string, Series>;
};
const field = (t: number) => new Date(t).toISOString().slice(0, 16);

/** The chosen sensors under each other, all on one time line. */
export function Recorder({ strip, api, units, kinds, latest, focus, want, lanes, first, begin, fresh, exact, old, tools, bare, tall, fixed }: Props) {
  const names = useMemo(() => lanes ?? [...strip.rows, ...(strip.share ? [SHARE] : [])], [lanes, strip.rows, strip.share]);
  const full: Window = useMemo(() => [strip.start, Math.max(strip.end, strip.start + MIN)], [strip.start, strip.end]);
  const [view, setView] = useState<Window | null>(begin ?? null), win = view ?? full;
  const trouble = useMemo(() => { const n = new Map<string, number>(); for (const m of strip.alarms) n.set(m.s, 2); for (const m of strip.faults) if (!n.has(m.s)) n.set(m.s, 1); return n; }, [strip.alarms, strip.faults]);
  const [picked, setPicked] = useState<string[]>(() => {
    if (lanes) return lanes.slice(0, MOST);
    const best = [...names].sort((a, b) => +(b === first) - +(a === first) || (trouble.get(b) ?? 0) - (trouble.get(a) ?? 0)).slice(0, 3);
    return names.filter((n) => best.includes(n));
  });
  const [data, setData] = useState<Record<string, Series>>(fixed ?? {}), [whole, setWhole] = useState<Series>();
  const [lost, setLost] = useState(false), [busy, setBusy] = useState(false), [hover, setHover] = useState<number | null>(null), [drag, setDrag] = useState<Window | null>(null);
  const [tip, setTip] = useState<{ x: number; y: number; head: string; text: string } | null>(null), [theme, setTheme] = useState(0), [width, setWidth] = useState(0), [text, setText] = useState("");
  const box = useRef<HTMLElement>(null), area = useRef<HTMLDivElement>(null), plots = useRef<Record<string, HTMLCanvasElement | null>>({}), band = useRef<HTMLCanvasElement>(null), navi = useRef<HTMLCanvasElement>(null), from = useRef<number | null>(null), under = useRef<string | undefined>(undefined);
  const shown = useMemo(() => { const s = picked.filter((n) => names.includes(n)); return s.length ? s : names.slice(0, 1); }, [picked, names]), unitOf = (n: string) => (n === SHARE ? "%" : units[n] ?? "");
  const wide = Math.max(1, width - LEFT - RIGHT);

  useEffect(() => {
    const watch = new ResizeObserver(() => setWidth(area.current?.clientWidth ?? 0)), again = () => setTheme((k) => k + 1);
    if (box.current) watch.observe(box.current);
    addEventListener("shift", again);
    document.fonts?.ready.then(again);
    return () => { watch.disconnect(); removeEventListener("shift", again); };
  }, []);

  useEffect(() => {
    if (!focus) return;
    const pad = Math.max((focus.b - focus.a) * 0.7, 25 * MIN);
    setView([Math.max(full[0], focus.a - pad), Math.min(full[1], focus.b + pad)]);
    if (names.includes(focus.s)) setPicked((p) => (p.includes(focus.s) ? p : [focus.s, ...p].slice(0, MOST)));
    if (box.current && box.current.getBoundingClientRect().top < 0) box.current.scrollIntoView({ block: "start" });
    // only a new choice moves the chart, not new readings
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [focus]);

  useEffect(() => { if (want && names.includes(want.s)) setPicked((p) => (p.includes(want.s) ? p : names.filter((x) => p.includes(x) || x === want.s).slice(0, MOST))); }, [want]); // eslint-disable-line react-hooks/exhaustive-deps

  const load = useCallback(async (n: string, q: string, signal: AbortSignal): Promise<Series | null> => {
    try { const r = await fetch(`${api}${api.includes("?") ? "&" : "?"}sensor=${encodeURIComponent(n)}${q}`, { signal }); return r.ok ? await r.json() : null; } catch { return null; }
  }, [api]);
  const [va, vb] = view ?? (exact ? full : [null, null]), list = shown.join("\n");
  useEffect(() => {
    if (fixed) return;
    const stop = new AbortController(), wait = setTimeout(async () => {
      setBusy(true);
      const q = va === null ? "" : `&start=${Math.floor(va)}&end=${Math.ceil(vb!)}`, ask = list.split("\n");
      const got = await Promise.all(ask.map(async (n) => [n, await load(n, q, stop.signal)] as const));
      if (stop.signal.aborted) return;
      const ok = got.filter((x) => x[1] !== null) as [string, Series][];
      setBusy(false); setLost(ask.length > 0 && !ok.length);
      if (ok.length) { setData(Object.fromEntries(ok)); if (va === null || (exact && view === null)) setWhole(ok[0][1]); }
    }, 60);
    return () => { clearTimeout(wait); stop.abort(); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [load, list, va, vb, fresh, exact]);

  // a chart that opens zoomed in still shows the whole period in the small one below
  useEffect(() => {
    if (fixed || bare || whole || va === null) return;
    const stop = new AbortController(), wait = setTimeout(async () => { const s = await load(list.split("\n")[0], exact ? `&start=${Math.floor(full[0])}&end=${Math.ceil(full[1])}` : "", stop.signal); if (s && !stop.signal.aborted) setWhole(s); }, 300);
    return () => { clearTimeout(wait); stop.abort(); };
  }, [fixed, bare, whole, va, load, list, exact, full]);

  const step = useMemo(() => STEPS.find((s) => (win[1] - win[0]) / s <= Math.max(2, wide / 86)) ?? STEPS[STEPS.length - 1], [win, wide]);
  const states = Object.values(data).find((s) => s.states)?.states ?? null, near = Math.max(((win[1] - win[0]) / 900) * 6, 90_000);
  const marksOf = useCallback((n: string) => ({ faults: strip.faults.filter((m) => m.s === n || m.s === ALL), alarms: strip.alarms.filter((m) => m.s === n || m.s === ALL) }), [strip.faults, strip.alarms]);
  const high = tall ?? (shown.length === 1 ? 260 : shown.length === 2 ? 170 : shown.length === 3 ? 124 : 96);

  useEffect(() => {
    if (!width) return;
    const ink = inks();
    for (const n of shown) { const c = plots.current[n]; if (c) lane(c, data[n], { win, ...marksOf(n), learn: [strip.learn0, strip.learn], step, onoff: kinds?.[n] === "switch" }, ink); }
    if (band.current) stateBand(band.current, states, win, ink);
  }, [shown, data, win, theme, width, step, marksOf, strip.learn0, strip.learn, kinds, states, high]);
  useEffect(() => { if (navi.current) small(navi.current, whole, full, strip, inks()); }, [whole, full, strip, theme, width]);

  const time = (e: Point<HTMLElement>) => { const b = area.current!.getBoundingClientRect(); return win[0] + Math.max(0, Math.min(1, (e.clientX - b.left - LEFT) / wide)) * (win[1] - win[0]); };
  const hitAt = (n: string | undefined, t: number) => { if (!n) return; const d = ((win[1] - win[0]) / wide) * 3, m = marksOf(n); return [...m.alarms, ...m.faults].find((x) => t >= x.a - d && t <= x.b + d); };
  const laneOf = (e: Point<HTMLElement>) => (e.target as HTMLElement).dataset.lane;

  function move(e: Point<HTMLDivElement>) {
    const t = time(e);
    setHover(t);
    if (from.current !== null) { setDrag([Math.min(from.current, t), Math.max(from.current, t)]); return setTip(null); }
    const hit = hitAt(laneOf(e), t);
    setTip(hit ? { x: e.clientX, y: e.clientY, head: `${hit.k ?? "Machine alarm"}, ${span(hit.a, hit.b)}`, text: said(hit.x) } : null);
  }
  function up(e: Point<HTMLDivElement>) {
    const a = from.current, t = time(e);
    from.current = null; setDrag(null);
    if (a === null) return;
    if (Math.abs(t - a) > ((win[1] - win[0]) / wide) * 8) return setView([Math.min(a, t), Math.max(Math.min(a, t) + MIN, Math.max(a, t))]);
    const hit = hitAt(under.current, t);
    if (hit) { const pad = Math.max((hit.b - hit.a) * 0.7, 25 * MIN); setView([Math.max(full[0], hit.a - pad), Math.min(full[1], hit.b + pad)]); }
  }
  const go = useCallback((a: number, size: number) => { const most = full[1] - full[0], s = Math.max(MIN, Math.min(size, most)), x = Math.max(full[0], Math.min(a, full[1] - s)); setView(s >= most - 1000 ? null : [x, x + s]); }, [full]);
  const zoom = (k: number, shift = 0, mid = (win[0] + win[1]) / 2) => { const size = (win[1] - win[0]) * k, f = (mid - win[0]) / (win[1] - win[0]); go(mid - f * size + shift * (win[1] - win[0]), size); };
  function key(e: React.KeyboardEvent) {
    if (/^(INPUT|SELECT)$/.test((e.target as HTMLElement).tagName)) return;
    const does: Record<string, () => void> = { ArrowLeft: () => zoom(1, -0.25), ArrowRight: () => zoom(1, 0.25), "+": () => zoom(0.5), "=": () => zoom(0.5), "-": () => zoom(2), "0": () => setView(null) };
    if (does[e.key]) { e.preventDefault(); does[e.key](); }
  }
  // the wheel zooms only with Ctrl or Shift, so the page still scrolls over a chart
  const wheel = useRef<(e: WheelEvent) => void>(() => {});
  wheel.current = (e) => { if (!e.ctrlKey && !e.shiftKey) return; e.preventDefault(); const b = area.current!.getBoundingClientRect(), t = win[0] + Math.max(0, Math.min(1, (e.clientX - b.left - LEFT) / wide)) * (win[1] - win[0]); zoom((e.deltaY || e.deltaX) > 0 ? 1.25 : 0.8, 0, t); };
  useEffect(() => { const el = area.current, f = (e: WheelEvent) => wheel.current(e); el?.addEventListener("wheel", f, { passive: false }); return () => el?.removeEventListener("wheel", f); }, []);

  const held = useRef<{ part: string; x: number; win: Window } | null>(null);
  function slide(e: Point<HTMLDivElement>) {
    const b = e.currentTarget.getBoundingClientRect(), T = (x: number) => full[0] + Math.max(0, Math.min(1, (x - b.left) / b.width)) * (full[1] - full[0]);
    if (e.type === "pointerdown") {
      e.currentTarget.setPointerCapture(e.pointerId);
      const part = (e.target as HTMLElement).dataset.part;
      let w = win;
      if (!part) { const size = view ? win[1] - win[0] : (full[1] - full[0]) / 6, a = Math.max(full[0], Math.min(T(e.clientX) - size / 2, full[1] - size)); w = [a, a + size]; setView(w); }
      held.current = { part: part ?? "all", x: T(e.clientX), win: w };
    } else if (e.type === "pointermove" && held.current) {
      const { part, x, win: w } = held.current, d = T(e.clientX) - x;
      if (part === "a") setView([Math.max(full[0], Math.min(w[0] + d, w[1] - MIN)), w[1]]);
      else if (part === "b") setView([w[0], Math.min(full[1], Math.max(w[1] + d, w[0] + MIN))]);
      else { const size = w[1] - w[0], a = Math.max(full[0], Math.min(w[0] + d, full[1] - size)); setView([a, a + size]); }
    } else held.current = null;
  }

  const px = (t: number) => LEFT + ((t - win[0]) / (win[1] - win[0])) * wide, pct = (t: number) => Math.max(0, Math.min(100, (100 * (t - full[0])) / (full[1] - full[0])));
  const ticks: number[] = [];
  for (let t = Math.ceil(win[0] / step) * step; t < win[1]; t += step) { const p = px(t); if (p > LEFT + 16 && p < LEFT + wide - 16) ticks.push(t); }
  const value = (n: string, v: number | null | undefined) => (v === null || v === undefined ? "" : kinds?.[n] === "switch" ? (v > 0.5 ? "On" : "Off") : `${num(v)}${unitOf(n) && ` ${unitOf(n)}`}`);
  /** One sensor at the cursor, or its newest value. */
  const read = (n: string) => {
    if (hover === null) return { v: latest?.[n], tone: "", text: "" };
    const m = marksOf(n), here = valueAt(data[n], hover, near), f = m.faults.find((x) => hover >= x.a && hover <= x.b), a = m.alarms.find((x) => hover >= x.a && hover <= x.b);
    return { v: here?.v, tone: here?.bad || f ? "doubt" : a ? "alarm" : "", text: f ? f.k ?? "Not trusted" : here?.bad ? "Not trusted" : a ? "Machine alarm" : "" };
  };
  const spans: [string, number][] = ([["1 h", 60], ["8 h", 480], ["1 day", 1440], ["7 days", 10_080], ["30 days", 43_200]] as [string, number][]).filter(([, m]) => m * MIN < full[1] - full[0] - MIN);
  const seen = new Set((states ?? []).map((s) => s[2])), q = text.trim().toLowerCase(), options = names.filter((n) => !q || `${n} ${pretty(n, unitOf(n))}`.toLowerCase().includes(q));
  const toggle = (n: string) => setPicked((p) => { const now = p.filter((x) => names.includes(x)); return now.includes(n) ? (now.length > 1 ? now.filter((x) => x !== n) : now) : names.filter((x) => now.includes(x) || x === n).slice(-MOST); });
  const cursor = hover !== null && hover >= win[0] && hover <= win[1] ? px(hover) : null;

  return (
    <section className={`trend ${names.length > 1 && !lanes ? "" : "one"} ${bare ? "bare-trend" : ""}`} ref={box} aria-label="Readings over time" onKeyDown={key}>
      {!bare && <header className="bar noprint">
        {tools}
        <div className="seg" role="group" aria-label="Length of time on the chart">{spans.map(([name, m]) => <button key={name} type="button" aria-pressed={!!view && Math.abs(view[1] - view[0] - m * MIN) < 1000} onClick={() => go((view?.[1] ?? full[1]) - m * MIN, m * MIN)}>{name}</button>)}<button type="button" aria-pressed={!view} onClick={() => setView(null)}>Whole period</button></div>
        <span className="range"><input type="datetime-local" aria-label="From" value={field(win[0])} min={field(full[0])} max={field(win[1])} onChange={(e) => { const t = Date.parse(`${e.target.value}Z`); if (t >= full[0] - MIN && t < win[1]) setView([Math.max(t, full[0]), win[1]]); }} /><i>to</i><input type="datetime-local" aria-label="To" value={field(win[1])} min={field(win[0])} max={field(full[1])} onChange={(e) => { const t = Date.parse(`${e.target.value}Z`); if (t > win[0] && t <= full[1] + MIN) setView([win[0], Math.min(t, full[1])]); }} /></span>
        <span className="seg" role="group" aria-label="Zoom"><button type="button" aria-label="Earlier" title="Earlier (left arrow)" disabled={!view} onClick={() => zoom(1, -0.5)}><Icon name="left" /></button><button type="button" aria-label="Zoom out" title="Zoom out (-)" disabled={!view} onClick={() => zoom(2)}><Icon name="minus" /></button><button type="button" aria-label="Zoom in" title="Zoom in (+)" onClick={() => zoom(0.5)}><Icon name="plus" /></button><button type="button" aria-label="Later" title="Later (right arrow)" disabled={!view} onClick={() => zoom(1, 0.5)}><Icon name="right" /></button></span>
      </header>}
      {names.length > 1 && !lanes && <div className="signals"><header><h2>Sensors</h2><span>{shown.length} of {names.length}</span></header>
        {names.length > 10 && <input type="search" placeholder="Filter" aria-label="Filter the sensors" value={text} onChange={(e) => setText(e.target.value)} />}
        <ul role="group" aria-label="Choose sensors">{options.map((n) => { const on = shown.includes(n), r = read(n), t = trouble.get(n); return (
          <li key={n}><button type="button" className="signal" aria-pressed={on} title={n} disabled={!on && shown.length >= MOST} onClick={() => toggle(n)}><i aria-hidden="true" /><span>{pretty(n, unitOf(n))}</span>{t && <em className={t === 2 ? "alarm" : "doubt"} title={t === 2 ? "Had an alarm in this period" : "Had a sensor problem in this period"} />}<b>{value(n, hover !== null && !on ? undefined : r.v)}</b></button></li>); })}
          {!options.length && <li className="hint pad">No sensor has this name.</li>}</ul></div>}
      <div className="lanes">
        <p className="now-line"><b>{hover === null ? span(win[0], win[1]) : `${day(hover)}, ${clock(hover, win[1] - win[0] < 7_200_000)}`}</b><span>{hover === null ? `${lasts((win[1] - win[0]) / 1000)}${view ? "" : ", the whole period"}` : "at the cursor"}</span>{busy && <i className="busy" aria-hidden="true" />}</p>
        <div className="area" ref={area} onPointerDown={(e) => { if (e.pointerType !== "touch" && e.button === 0) { from.current = time(e); under.current = laneOf(e); e.currentTarget.setPointerCapture(e.pointerId); } }} onPointerMove={move}
          onPointerUp={(e) => { if (e.pointerType === "touch") { from.current = time(e); under.current = laneOf(e); } up(e); }} onPointerLeave={() => { if (from.current === null) { setHover(null); setTip(null); } }}>
          {shown.map((n) => { const r = read(n), m = marksOf(n), s = data[n], y = s?.range && r.v !== null && r.v !== undefined && hover !== null ? (kinds?.[n] === "switch" ? 1 - (r.v + 0.15) / 1.3 : 1 - (r.v - s.range[0]) / (s.range[1] - s.range[0])) : null; return (
            <div className="lane" key={n} data-sensor={n}>
              {!(bare && shown.length === 1) && <p><b>{pretty(n, unitOf(n))}</b><span className={r.tone}>{value(n, r.v)}{hover === null && r.v !== null && r.v !== undefined && (old ? " last" : " now")}</span>{r.text && <em className={r.tone}>{r.text}</em>}</p>}
              <div className="plot"><canvas style={{ height: high }} data-lane={n} ref={(c) => { plots.current[n] = c; }} role="img" aria-label={`${pretty(n, unitOf(n))}: ${many(m.alarms.length, "machine alarm")} and ${many(m.faults.length, "sensor problem")}. The lists below say the same in words.`} />
                {cursor !== null && y !== null && y >= -0.02 && y <= 1.02 && <i className={`dot ${r.tone}`} style={{ left: cursor, top: 7 + y * (high - 14) }} />}</div>
            </div>); })}
          {(states || !bare) && <canvas className="states" ref={band} role="img" aria-label="When the machine was off, idle or loaded" />}
          <div className="axis" aria-hidden="true">{ticks.map((t) => <span key={t} className={t % 86_400_000 ? "" : "day"} style={{ left: px(t) }}>{step < 86_400_000 && t % 86_400_000 ? clock(t) : day(t)}</span>)}{cursor !== null && <b style={{ left: Math.max(LEFT + 30, Math.min(LEFT + wide - 30, cursor)) }}>{clock(hover!, win[1] - win[0] < 7_200_000)}</b>}</div>
          {cursor !== null && <i className="cursor" style={{ left: cursor }} />}
          {drag && <i className="chosen" style={{ left: px(drag[0]), width: px(drag[1]) - px(drag[0]) }} />}
        </div>
        {!bare && <div className="navi noprint" style={{ marginLeft: LEFT, marginRight: RIGHT }} title="Drag the window to move through the whole period" aria-hidden="true" onPointerDown={slide} onPointerMove={slide} onPointerUp={slide} onPointerCancel={slide}><canvas ref={navi} />
          <i className="w" data-part="all" style={{ left: `${pct(win[0])}%`, width: `${pct(win[1]) - pct(win[0])}%` }}><u data-part="a" /><u data-part="b" /></i></div>}
        {!bare && <p className="key">
          {strip.alarms.length > 0 && <span><i className="alarm" />Machine alarm</span>}{strip.faults.length > 0 && <span><i className="doubt" />Sensor not trusted</span>}{shown.some((n) => data[n]?.hi || data[n]?.lo) && <span><i className="limit" />Limit</span>}
          {[...seen].filter((s) => s !== "unknown").map((s) => <span key={s}><i style={{ background: `var(--${s === "off" || s === "idle" ? s : "loaded"})` }} />{stateName(s)}</span>)}{strip.learn > strip.learn0 && <span><i className="learn" />Learning, until {stamp(strip.learn)}</span>}
          <span className="noprint mouse">Drag on the chart to zoom in, or use Ctrl and the wheel.</span></p>}
        {lost && <p className="problem" role="alert">The readings could not be loaded. Check that the app is still running.</p>}
      </div>
      {tip && <div className="tip" style={{ left: Math.max(8, Math.min(tip.x + 14, innerWidth - 336)), top: tip.y > innerHeight - 130 ? tip.y - 90 : tip.y + 18 }}><b>{tip.head}</b>{tip.text}</div>}
    </section>
  );
}

export const recorderNames = { SHARE, ALL } as const;
