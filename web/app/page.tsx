"use client";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import { Act, Dialog, Loading, Page, Panel, Since, Trouble, status, useShell } from "@/components/bits";
import { type Col, Grid } from "@/components/grid";
import { Icon } from "@/components/icons";
import { Verdict, isSilent, low, sentence } from "@/components/parts";
import { type Mark, Recorder, recorderNames } from "@/components/recorder";
import { about, kinds } from "@/components/recording";
import { Scheme, Symbol, shapeOf } from "@/components/scheme";
import { says } from "@/components/shell";
import { Values, rowsOf } from "@/components/values";
import { Strip24 } from "@/components/strip24";
import { Sample, Upload } from "@/components/upload";
import { type Json, useData } from "@/lib/api";
import { ago, num, pretty, span, stateName } from "@/lib/format";

export default function Overview() {
  const { data, error } = useData("/", 10_000);
  if (!data) return error ? <Trouble error={error} /> : <Loading />;
  return data.machines.length ? <Plant d={data} /> : data.runs.length ? <OnlyFiles d={data} /> : <Welcome d={data} />;
}

/* ---------------------------------------------------------------- the plant: numbers, one machine in detail, and all of them in a table */

const troubled = (m: Json) => m.alarms > 0 || ["alarm", "warn"].includes(status(m.status).tone);

function Plant({ d }: { d: Json }) {
  const ms: Json[] = d.machines, [chosen, setChosen] = useState<number | null>(null);
  const worst = useMemo(() => [...ms].sort((a, b) => +troubled(b) - +troubled(a) || +!!b.last_t - +!!a.last_t || +(d.queue[0]?.machine_id === b.id) - +(d.queue[0]?.machine_id === a.id) || a.name.localeCompare(b.name, "en", { numeric: true }))[0], [ms, d.queue]);
  const m = ms.find((x) => x.id === chosen) ?? worst, alarm: Json | undefined = d.queue.find((a: Json) => a.machine_id === m.id);
  const sum = (f: (m: Json) => number) => ms.reduce((n, x) => n + f(x), 0), live = ms.filter((x) => ["on", "learn"].includes(status(x.status).tone)).length, silent = ms.filter((x) => x.last_t && status(x.status).tone === "alarm").length;
  const hours: number[][] = Object.values(d.day.machines as Record<string, Json>).flatMap((x) => x.hours), known = hours.reduce((n, h) => n + h[1], 0), loaded = hours.reduce((n, h) => n + h[2], 0), alarms = sum((x) => x.alarms), faults = sum((x) => x.summary?.faults ?? 0), early = sum((x) => x.early ?? 0);
  const newest = Math.max(0, ...ms.map((x) => x.last_t ?? 0));
  return (
    <Page title="Overview" lead={newest ? <>Newest reading <Since t={newest} /></> : "No machine sends readings yet."}
      acts={d.can_edit && <><Dialog title="Check a file" button={<><Icon name="file" />Check a file</>}>{() => <div className="stack"><Upload max={d.max_mb} /><p className="hint">No file ready? <Sample className="text">Try the sample</Sample>, one invented week of an air compressor.</p></div>}</Dialog><Link className="button" href="/machines/new"><Icon name="plus" />Add a machine</Link></>}>
      <dl className="kpis">
        <Kpi name="Machines sending" value={`${live} of ${ms.length}`} note={silent ? `${silent} silent` : live < ms.length ? `${ms.length - live} not connected` : "All connected"} tone={silent ? "alarm" : ""} />
        <Kpi name="Open alarms" value={alarms} note={alarms ? "Wait for an answer" : "Nothing to answer"} tone={alarms ? "alarm" : ""} href="/alarms" />
        <Kpi name="Sensor problems" value={faults} note="On all machines, right now" tone={faults ? "doubt" : ""} href="/alarms?view=all&kind=fault" />
        {d.phase >= 3 && <Kpi name="Early warnings" value={early} note="Moving towards a limit" tone={early ? "warn" : ""} href="/alarms?view=all&kind=early" />}
        <Kpi name="Loaded time" value={known ? `${Math.round((100 * loaded) / known)}%` : "None"} note="Of the last 24 hours" />
      </dl>
      <Focus key={m.id} m={m} alarm={alarm} edit={d.can_edit} />
      <Machines ms={ms} day={d.day} phase={d.phase} now={m.id} pick={setChosen} />
      {d.runs.length > 0 && <Reports runs={d.runs} edit={d.can_edit} />}
    </Page>
  );
}

function Kpi({ name, value, note, tone = "", href }: { name: string; value: string | number; note: string; tone?: string; href?: string }) {
  const body = <><dt>{name}</dt><dd className={tone}>{typeof value === "number" ? value.toLocaleString("en") : value}</dd><dd className="sub">{note}</dd></>;
  return href ? <Link className="kpi" href={href}>{body}</Link> : <div className="kpi">{body}</div>;
}

function Focus({ m, alarm, edit }: { m: Json; alarm?: Json; edit: boolean }) {
  const { data: d } = useData(`/machine/${m.id}`, 15_000), { fault_names } = useShell(), [picked, setPicked] = useState<string | null>(null);
  const live = d && d.page !== "machine_wait", rows = useMemo(() => (live ? rowsOf(d, fault_names) : []), [d, live, fault_names]);
  const cur = rows.find((p) => p.name === picked) ?? rows.find((p) => p.alarm && p.alarm.id === alarm?.id) ?? rows[0], shape = shapeOf(m), bad = new Set(rows.filter((p) => p.tone === "red").map((p) => p.part));
  const state = m.summary?.state, s = says(m), a = cur?.alarm ?? alarm, r = a?.reasons.find((x: Json) => x.sensor === cur?.name) ?? a?.reasons[0], silent = a && isSilent(a), p = a?.parts.find((x: Json) => x.sensor === r?.sensor);
  const lanes = useMemo(() => (cur ? [cur.name] : []), [cur?.name]); // eslint-disable-line react-hooks/exhaustive-deps
  const running = ["loaded", "running"].includes(state) && ["on", "learn"].includes(status(m.status).tone);
  return (
    <section className="focus" aria-label={`${m.name} in detail`}>
      <header><Symbol m={m} tone={s.tone} size={22} /><h2><Link href={`/machine?id=${m.id}`}>{m.name}</Link></h2><span>{m.type}</span>{state && state !== "unknown" && <span className={`state ${state}`}>{stateName(state)}</span>}<span className="push">{m.last_t ? <>Last reading <Since t={m.last_t} /></> : "No reading yet"}</span><Link className="button small" href={`/machine?id=${m.id}`}>Open<Icon name="right" /></Link></header>
      {a && <div className="answer"><Icon name={silent ? "silent" : "alarm"} size={20} /><div><h3>{silent ? `No readings arrive from ${m.name}` : r?.sensor === recorderNames.SHARE ? "Loaded more than usual" : `The ${low(r?.sensor ?? "", p?.unit)} ${a.end < (m.last_t ?? 0) - 300_000 ? "was" : "is"} too ${p?.side === "below" ? "low" : "high"}`}</h3><p>{silent ? "Check the gateway, its power and its network." : sentence(r?.text ?? "")}</p></div>
        <div className="acts">{edit && !silent && <Verdict key={a.id} to={`/alarm/${a.id}/answer`} plain />}<Link className="button" href={`/alarm?id=${a.id}`}>Open the alarm</Link></div></div>}
      {!d ? <div className="pad"><Loading /></div> : !live ? <div className="split-2"><Scheme shape={shape} pins={[]} bad={bad} label={`Flow diagram of ${m.name}`} /><div className="pad"><h3>{d.m.last_t ? "Readings arrive" : "No gateway is connected yet"}</h3><p className="hint">{d.m.last_t ? "After about half an hour the app guesses the setup." : "The gateway sends the readings. It needs a key, which you get on the next page."}</p>{edit && !d.m.last_t && <p className="end"><Link className="button main" href={`/machine/connect?id=${m.id}`}><Icon name="connections" />Connect it</Link></p>}</div></div>
        : <div className="split-2">
          <div className="left"><Scheme shape={shape} pins={rows} bad={bad} now={cur?.name} pick={setPicked} run={running} label={`Flow diagram of ${m.name}.${bad.size ? " The parts with an open alarm are red." : ""}`} />
            {cur && <div className="under"><p><b>{cur.label}</b><span>last 24 hours</span><Link className="push" href={`/machine?id=${m.id}&s=${encodeURIComponent(cur.name)}`}>See the readings</Link></p><Recorder key={cur.name} strip={d.strip} api={`/api/machine/${m.id}/series?days=1`} units={about(d.names, d.cfg)} kinds={kinds(d.names, d.cfg)} latest={d.latest} lanes={lanes} fresh={d.m.checked} bare tall={118} /></div>}</div>
          <Values rows={rows} now={cur?.name} pick={setPicked} /></div>}
    </section>
  );
}

/* ---------------------------------------------------------------- all machines */

function Machines({ ms, day, phase, now, pick }: { ms: Json[]; day: Json; phase: number; now: number; pick: (id: number) => void }) {
  const [q, setQ] = useState(""), [type, setType] = useState(""), [st, setSt] = useState(""), router = useRouter();
  const types = [...new Set(ms.map((m) => m.type).filter(Boolean))].sort() as string[], group = (m: Json) => (troubled(m) ? "bad" : m.last_t ? "ok" : "wait"), words = q.trim().toLowerCase();
  const base = ms.filter((m) => (!type || m.type === type) && (!words || `${m.name} ${m.type}`.toLowerCase().includes(words))), rows = base.filter((m) => !st || group(m) === st), n = (g: string) => base.filter((m) => group(m) === g).length;
  const cols: Col<Json>[] = [
    { key: "name", name: "Machine", w: "minmax(150px, 1.2fr)", sort: (m) => m.name, cell: (m) => <span className="with-symbol"><Symbol m={m} tone={says(m).tone} /><Link href={`/machine?id=${m.id}`}><b>{m.name}</b></Link></span> },
    { key: "type", name: "Type", w: "minmax(110px, 160px)", from: 900, sort: (m) => m.type, cell: (m) => m.type },
    { key: "status", name: "Status", w: "minmax(130px, 190px)", sort: (m) => (troubled(m) ? 0 : m.last_t ? 1 : 2), cell: (m) => { const s = says(m); return <span className={`lamp ${s.tone}`}><i aria-hidden="true" /><span>{s.text}</span></span>; } },
    { key: "day", name: "Last 24 hours", w: "minmax(160px, 1.6fr)", from: 700, cell: (m) => (m.last_t ? <Strip24 from={day.from} to={day.to} d={day.machines[m.id]} /> : <span className="hint">No reading yet</span>) },
    { key: "v", name: "Value", w: "96px", num: true, from: 480, sort: (m) => m.reading?.value, cell: (m) => (m.reading ? <b title={pretty(m.reading.sensor, m.reading.unit)}>{num(m.reading.value)} {m.reading.unit}</b> : "") },
    { key: "a", name: "Alarms", w: "76px", num: true, from: 560, sort: (m) => m.alarms, cell: (m) => (m.alarms ? <span className="count alarm">{m.alarms}</span> : "0") },
    { key: "f", name: "Sensor problems", w: "124px", num: true, from: 1000, sort: (m) => m.summary?.faults ?? 0, cell: (m) => (m.summary?.faults ? <span className="count doubt">{m.summary.faults}</span> : "0") },
    ...(phase >= 3 ? [{ key: "e", name: "Early warnings", w: "112px", num: true, from: 1120, sort: (m: Json) => m.early ?? 0, cell: (m: Json) => (m.early ? <span className="count warn">{m.early}</span> : "0") }] : []),
    { key: "t", name: "Last reading", w: "104px", num: true, from: 820, sort: (m) => m.last_t, cell: (m) => (m.last_t ? ago(m.last_t) : "") },
  ];
  return (
    <Panel title="Machines" side={<div className="bar"><div className="seg" role="group" aria-label="Show">{[["", "All", base.length], ["bad", "Needs you", n("bad")], ["ok", "Fine", n("ok")], ["wait", "Waiting", n("wait")]].map(([k, t, c]) => <button key={k as string} type="button" aria-pressed={st === k} onClick={() => setSt(k as string)}>{t}<b>{c}</b></button>)}</div>
      {types.length > 1 && <select aria-label="Type" value={type} onChange={(e) => setType(e.target.value)}><option value="">All types</option>{types.map((t) => <option key={t}>{t}</option>)}</select>}<input type="search" placeholder="Find a machine" aria-label="Find a machine in the table" value={q} onChange={(e) => setQ(e.target.value)} /></div>} flush>
      <Grid label="All machines" rows={rows} cols={cols} id={(m) => String(m.id)} picked={String(now)} pick={(m) => { if (innerWidth < 760) return router.push(`/machine?id=${m.id}`); pick(m.id); }} high="420px" empty={<><b>No machine matches</b><p>Take a filter away.</p></>} />
      <p className="key"><span><i style={{ background: "var(--loaded)" }} />Loaded</span><span><i style={{ background: "var(--idle)" }} />Idle</span><span><i style={{ background: "var(--off)" }} />Off</span><span><i className="alarm" />Alarm</span><span><i className="doubt" />Sensor problem</span></p>
    </Panel>
  );
}

/* ---------------------------------------------------------------- reports from files */

function Reports({ runs, edit }: { runs: Json[]; edit: boolean }) {
  const cols: Col<Json>[] = [
    { key: "name", name: "File", w: "minmax(180px, 1.4fr)", sort: (r) => r.name, cell: (r) => <Link href={r.done ? `/report?id=${r.id}` : `/report/setup?id=${r.id}`}><b>{r.name}</b></Link> },
    { key: "t", name: "Readings from", w: "minmax(150px, 1fr)", from: 640, sort: (r) => r.start, cell: (r) => (r.done ? span(r.start / 1e6, r.end / 1e6) : <Link href={`/report/setup?id=${r.id}`}>Not checked yet. Finish the setup</Link>) },
    { key: "rows", name: "Rows", w: "100px", num: true, from: 760, sort: (r) => r.rows, cell: (r) => r.rows?.toLocaleString("en") },
    { key: "f", name: "Sensor problems", w: "124px", num: true, from: 560, sort: (r) => r.faults, cell: (r) => r.faults },
    { key: "a", name: "Alarms", w: "76px", num: true, sort: (r) => r.messages, cell: (r) => r.messages },
    { key: "s", name: "With simple limits", w: "134px", num: true, from: 900, sort: (r) => r.simple, cell: (r) => r.simple?.toLocaleString("en") },
    ...(edit ? [{ key: "x", name: "", w: "48px", num: true, cell: (r: Json) => <Act to={`/run/${r.id}/delete`} className="square" ask={[`Delete the report on ${r.name}, and the copy of its file?`, "Delete the report"]} done="Report deleted."><Icon name="remove" /><span className="sr">Delete the report on {r.name}</span></Act> }] : []),
  ];
  return <Panel title="Reports from files" flush><Grid label="Reports from files" rows={runs} cols={cols} id={(r) => r.id} high="320px" empty="" /></Panel>;
}

function OnlyFiles({ d }: { d: Json }) {
  return (
    <Page title="Check a file" lead="Upload old readings of one machine. You get the readings you cannot trust, and the alarms that matter.">
      {d.can_edit && <Start d={d} />}
      <Reports runs={d.runs} edit={d.can_edit} />
    </Page>
  );
}

function Start({ d }: { d: Json }) {
  return (
    <div className="start"><Upload max={d.max_mb} />
      <Sample className="way"><b>Try the sample</b><small>One invented week of an air compressor, with faults planted in it.</small></Sample>
      {d.phase >= 2 && <Link className="way" href="/machines/new"><Icon name="connections" size={24} /><span><b>Connect a machine</b><small>Readings arrive all day, and the right person gets a message.</small></span></Link>}</div>
  );
}

/* ---------------------------------------------------------------- the first visit */

function Welcome({ d }: { d: Json }) {
  useEffect(() => { document.title = "Sensor Check"; }, []);
  return (
    <Page title="Check your first readings" lead="Sensor Check finds the broken sensors first, and then raises alarms only from the healthy ones.">
      {d.can_edit ? <Start d={d} /> : <p className="notice">There is nothing here yet. An engineer or manager can upload the first file.</p>}
      <Lesson />
    </Page>
  );
}

/** How to read a chart, drawn by the same code that draws every chart. */
function Lesson() {
  const T = 1_440_000, H = 3_600_000, start = Date.UTC(2026, 0, 5), end = start + 24 * H, wave = (y: number, a: number, k: number) => (t: number) => y + a * Math.sin(t / T / 1.7 + k) + a * 0.5 * Math.sin(t / T / 0.6 + 2 * k);
  const names = ["Air pressure", "Oil temperature", "Motor current"], faults: Mark[] = [{ s: names[1], a: start + 9 * H, b: start + 16 * H, x: "The sensor froze. No alarm comes from it", k: "Frozen reading" }], alarms: Mark[] = [{ s: names[2], a: start + 14 * H, b: start + 17 * H, x: "Too high for too long. This one is an alarm" }];
  return (
    <Panel title="How to read a chart" hint="Red is the machine. Violet is a sensor you cannot trust, so no alarm comes from it. A dashed line is a limit.">
      <Recorder strip={{ start, end, learn0: 0, learn: 0, rows: names, share: false, faults, alarms }} api="" units={{ [names[0]]: "bar", [names[1]]: "°C", [names[2]]: "A" }} lanes={names} bare tall={76}
        fixed={Object.fromEntries(names.map((n, i) => {
          const f = [wave(7.6, 0.16, 1), wave(61, 1.6, 3), wave(5.6, 0.25, 2)][i], xs = Array.from({ length: 481 }, (_, j) => start + (j * 24 * H) / 480), froze = f(start + 9 * H), bad = (t: number) => i === 1 && t >= faults[0].a && t <= faults[0].b, lim = [[7.0, 8.3], [50, 70], [null, 7.4]][i];
          const line = (v: number | null): [number[], (number | null)[]] | null => (v === null ? null : [[start, end], [v, v]]);
          return [n, { good: [xs, xs.map((t) => (bad(t) ? null : i === 2 && t >= alarms[0].a && t <= alarms[0].b ? 8.6 + 0.1 * Math.sin(t / T) : f(t)))], bad: i === 1 ? [xs.filter(bad), xs.filter(bad).map(() => froze)] : [[], []], lo: line(lim[0]), hi: line(lim[1]), range: [[6.8, 8.5], [47, 73], [4.6, 9.2]][i] as [number, number], states: [[start, start + 2 * H, "off"], [start + 2 * H, start + 8 * H, "loaded"], [start + 8 * H, start + 10 * H, "idle"], [start + 10 * H, start + 21 * H, "loaded"], [start + 21 * H, end, "off"]] as [number, number, string][] }];
        }))} />
    </Panel>
  );
}
