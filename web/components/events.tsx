"use client";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { Json } from "@/lib/api";
import { clock, day, lasts, pretty, wall } from "@/lib/format";
import { useShell } from "./bits";
import { type Col, Grid } from "./grid";
import { Icon } from "./icons";
import { recorderNames } from "./recorder";

/** One thing that happened. Times are on the clock of the site. */
export type Event = { key: string; id: number | string; kind: "alarm" | "fault" | "early"; machine_id?: number; machine?: string; sensor: string; type?: string | null; text: string; start: number; end: number; answer?: string | null; raw: Json };
export type Counts = { alarm: number; fault: number; early?: number };
type Filter = { kind: string; machine: string; sensor: string; type: string; state: string; q: string; from: string; to: string };
const NONE: Filter = { kind: "", machine: "", sensor: "", type: "", state: "", q: "", from: "", to: "" };
export const KIND = { alarm: "Machine alarm", fault: "Sensor problem", early: "Early warning" } as const;
const ICON = { alarm: "alarm", fault: "fault", early: "early" } as const;

export function toEvent(x: Json): Event {
  return { key: `${x.kind}${x.id}`, id: x.id, kind: x.kind, machine_id: x.machine_id, machine: x.machine, sensor: x.sensor, type: x.type, text: x.text, start: wall(x.start), end: wall(x.end), answer: x.answer, raw: x };
}
export const sayEvent = (e: Event, unit = "") => { const name = e.sensor === recorderNames.ALL ? "All sensors" : e.sensor === recorderNames.SHARE ? "" : e.kind === "fault" ? pretty(e.sensor, unit) : "", t = e.text.replace(/[A-Za-z0-9]+(?:_[A-Za-z0-9]+)+/g, (m) => pretty(m)); return name ? `${name}: ${/^[A-Z][a-z]/.test(t) ? t.charAt(0).toLowerCase() + t.slice(1) : t}` : t; };

/** Rows that the server finds, page after page. */
function useServer(f: Filter, live: boolean) {
  const [got, setGot] = useState<{ rows: Event[]; count: Counts | null; after: string | null; error: string }>({ rows: [], count: null, after: null, error: "" }), [busy, setBusy] = useState(true);
  const run = useRef(0), pages = useRef(1), query = useMemo(() => new URLSearchParams(Object.entries(f).filter(([, v]) => v)).toString(), [f]);
  const ask = useCallback(async (after: string) => { const r = await fetch(`/api/app/events?${query}&after=${encodeURIComponent(after)}`), j = await r.json().catch(() => ({})); if (!r.ok || !j.rows) throw new Error(j.text ?? "The list could not be loaded. Check that the app is still running."); return j; }, [query]);
  const load = useCallback(async (quiet: boolean) => {
    const id = ++run.current;
    if (!quiet) setBusy(true);
    try { const j = await ask(""); if (id === run.current) { pages.current = 1; setGot({ rows: j.rows.map(toEvent), count: j.count, after: j.after, error: "" }); } }
    catch (e) { if (id === run.current) setGot((g) => ({ ...g, error: (e as Error).message })); }
    if (id === run.current) setBusy(false);
  }, [ask]);
  useEffect(() => {
    const wait = setTimeout(() => load(false), 180), again = () => load(true);
    addEventListener("changed", again);
    // new rows join by themselves, but never while someone reads further down
    const t = live ? setInterval(() => { if (!document.hidden && pages.current === 1) load(true); }, 20_000) : undefined;
    return () => { clearTimeout(wait); clearInterval(t); removeEventListener("changed", again); };
  }, [load, live]);
  const more = useCallback(async () => {
    if (!got.after || busy) return;
    const id = run.current;
    setBusy(true);
    try { const j = await ask(got.after); if (id === run.current) { pages.current++; setGot((g) => { const have = new Set(g.rows.map((r) => r.key)); return { ...g, rows: [...g.rows, ...j.rows.map(toEvent).filter((r: Event) => !have.has(r.key))], after: j.after }; }); } } catch { /* the next scroll asks again */ }
    if (id === run.current) setBusy(false);
  }, [ask, busy, got.after]);
  return { ...got, busy, more: got.after ? more : null };
}

/** The same filters for rows that are already here, from the report on a file. */
function useLocal(all: Event[], f: Filter) {
  return useMemo(() => {
    const words = f.q.toLowerCase().split(/\s+/).filter(Boolean), a = f.from ? Date.parse(`${f.from}Z`) : -Infinity, b = f.to ? Date.parse(`${f.to}Z`) : Infinity;
    const base = all.filter((e) => e.end >= a && e.start <= b && (!f.sensor || e.sensor === f.sensor || e.raw.parts?.includes(f.sensor)) && (!f.type || e.type === f.type)
      && (!f.state || (e.kind === "alarm" && (f.state === "open" ? !e.answer : f.state === "answered" ? !!e.answer : e.answer === f.state))) && (!words.length || words.every((w) => `${e.text} ${e.text.replaceAll("_", " ")} ${e.sensor} ${e.raw.note ?? ""}`.toLowerCase().includes(w))));
    const count: Counts = { alarm: 0, fault: 0, early: 0 };
    for (const e of base) count[e.kind]!++;
    return { rows: f.kind ? base.filter((e) => e.kind === f.kind) : base, count };
  }, [all, f]);
}

type Props = { machine?: number; sensors?: string[]; units?: Record<string, string>; pick: (e: Event | null) => void; picked?: string | null; start?: Partial<Filter>; high?: string };
type Found = { rows: Event[]; count: Counts | null; busy?: boolean; more?: (() => void) | null; error?: string };

/** Alarms, sensor problems and early warnings in one table. The server filters, so the list can be any length. */
export function EventLog(p: Props) {
  const [f, setF, base] = useFilter(p), got = useServer(f, true);
  return <Log {...p} f={f} setF={setF} base={base} got={got} />;
}
export function LocalLog({ all, ...p }: Props & { all: Event[] }) {
  const [f, setF, base] = useFilter(p), got = useLocal(all, f);
  return <Log {...p} f={f} setF={setF} base={base} got={got} local />;
}
function useFilter({ machine, start }: Props) {
  const [base] = useState<Filter>(() => ({ ...NONE, ...start, machine: machine ? String(machine) : start?.machine ?? "" }));
  const [f, setF] = useState(base);
  return [f, setF, base] as const;
}

function Log({ machine, sensors, units, pick, picked, high, f, setF, base, got, local }: Props & { f: Filter; setF: (f: (x: Filter) => Filter) => void; base: Filter; got: Found; local?: boolean }) {
  const { fault_names, machines, phase } = useShell(), set = (v: Partial<Filter>) => setF((x) => ({ ...x, ...v })), changed = (Object.keys(NONE) as (keyof Filter)[]).some((k) => f[k] !== base[k]);
  const [words, setWords] = useState(f.q), c = got.count, total = c ? c.alarm + c.fault + (c.early ?? 0) : 0, all = !machine && !local, unit = (e: Event) => units?.[e.sensor] ?? "";
  useEffect(() => { const t = setTimeout(() => setF((x) => (x.q === words ? x : { ...x, q: words })), 250); return () => clearTimeout(t); }, [words, setF]);
  // the first row opens by itself, and a chosen row stays chosen and up to date while the filters let it through
  useEffect(() => { if (!got.busy) pick(got.rows.find((x) => x.key === picked) ?? got.rows[0] ?? null); }, [got.rows]); // eslint-disable-line react-hooks/exhaustive-deps
  const cols: Col<Event>[] = [
    { key: "t", name: "Start", w: "118px", sort: local ? (e) => e.start : undefined, cell: (e) => <span className="v">{day(e.start)} <b>{clock(e.start)}</b></span> },
    { key: "kind", name: "Kind", w: "148px", from: 620, sort: local ? (e) => e.kind : undefined, cell: (e) => <span className={`kind ${e.kind}`}><Icon name={ICON[e.kind]} />{e.kind === "fault" && e.type ? fault_names[e.type] : KIND[e.kind]}</span> },
    ...(all ? [{ key: "m", name: "Machine", w: "minmax(110px, 160px)", cell: (e: Event) => e.machine }] : []),
    { key: "text", name: "What happened", w: "minmax(180px, 1fr)", cell: (e) => <span title={sayEvent(e, unit(e))}>{sayEvent(e, unit(e))}</span> },
    { key: "d", name: "Lasted", w: "84px", num: true, from: 760, sort: local ? (e) => e.end - e.start : undefined, cell: (e) => (e.end - e.start > 60_000 ? lasts((e.end - e.start) / 1000) : "") },
    { key: "a", name: "Answer", w: "100px", from: 700, sort: local ? (e) => (e.kind === "alarm" ? e.answer ?? "0" : null) : undefined, cell: (e) => (e.kind !== "alarm" ? "" : e.answer === "real" ? "Real problem" : e.answer === "false" ? "False alarm" : <span className="open-tag">Not answered</span>) },
  ];
  const Kind = ({ k, name, n }: { k: string; name: string; n?: number }) => <button type="button" aria-pressed={f.kind === k} onClick={() => set({ kind: k })}>{name}{n !== undefined && <b>{n.toLocaleString("en")}</b>}</button>;
  return (
    <div className="log">
      <div className="bar noprint">
        <div className="seg" role="group" aria-label="Kind"><Kind k="" name="All" n={c ? total : undefined} /><Kind k="alarm" name="Alarms" n={c?.alarm} /><Kind k="fault" name="Sensor problems" n={c?.fault} />{phase >= 3 && c?.early !== undefined && <Kind k="early" name="Early warnings" n={c.early} />}</div>
        <input type="search" className="grow" placeholder="Search the words" aria-label="Search the words" value={words} onChange={(e) => setWords(e.target.value)} />
        {all && machines.length > 1 && <select aria-label="Machine" value={f.machine} onChange={(e) => set({ machine: e.target.value })}><option value="">All machines</option>{machines.map((m: Json) => <option key={m.id} value={m.id}>{m.name}</option>)}</select>}
        {sensors && sensors.length > 1 && <select aria-label="Sensor" value={f.sensor} onChange={(e) => set({ sensor: e.target.value })}><option value="">All sensors</option>{sensors.map((n) => <option key={n} value={n}>{pretty(n, units?.[n])}</option>)}</select>}
        <select aria-label="Kind of sensor problem" value={f.type} onChange={(e) => set({ type: e.target.value, ...(e.target.value ? { state: "", kind: f.kind === "fault" ? "fault" : "" } : {}) })}><option value="">Every problem</option>{Object.entries(fault_names as Record<string, string>).map(([k, n]) => <option key={k} value={k}>{n}</option>)}</select>
        <select aria-label="Answer" value={f.state} onChange={(e) => set({ state: e.target.value, ...(e.target.value ? { type: "", kind: f.kind === "alarm" ? "alarm" : "" } : {}) })}><option value="">Any answer</option><option value="open">Not answered</option><option value="real">Real problem</option><option value="false">False alarm</option></select>
        <span className="range"><input type="date" aria-label="From this day" value={f.from.slice(0, 10)} max={f.to.slice(0, 10) || undefined} onChange={(e) => set({ from: e.target.value && `${e.target.value}T00:00` })} /><i>to</i><input type="date" aria-label="To this day" value={f.to.slice(0, 10)} min={f.from.slice(0, 10) || undefined} onChange={(e) => set({ to: e.target.value && `${e.target.value}T23:59` })} /></span>
        {changed && <button type="button" className="square" title="Clear the filters" aria-label="Clear the filters" onClick={() => { setF(() => base); setWords(base.q); }}><Icon name="clear" /></button>}
      </div>
      {got.error && <p className="problem" role="alert">{got.error}</p>}
      <Grid label="What happened" rows={got.rows} cols={cols} id={(e) => e.key} pick={pick} picked={picked ?? null} busy={got.busy} more={got.more} high={high} tone={(e) => (e.kind === "alarm" && !e.answer ? "red" : "")}
        empty={changed ? <><b>Nothing matches these filters</b><p>Take one away, or choose a longer time.</p></> : <><b>Nothing happened yet</b><p>Alarms and sensor problems appear here.</p></>} />
      <p className="g-foot">{got.rows.length.toLocaleString("en")} of {(f.kind ? c?.[f.kind as keyof Counts] ?? 0 : total).toLocaleString("en")} shown{got.more ? ". More rows load when you scroll." : ""}</p>
    </div>
  );
}
