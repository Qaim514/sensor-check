"use client";
import { useRouter, useSearchParams } from "next/navigation";
import { useMemo, useRef, useState } from "react";
import { AlarmDetail } from "@/components/alarm";
import { Links, Loading, Page, Trouble, useHash, useShell } from "@/components/bits";
import { type Event, EventLog } from "@/components/events";
import { type Col, Grid } from "@/components/grid";
import { Inspector } from "@/components/inspector";
import { seen, sentence } from "@/components/parts";
import { type Json, useData } from "@/lib/api";
import { ago, stamp, wall } from "@/lib/format";

const Views = ({ now, open }: { now: string; open: number }) => <Links label="Alarms" items={[["/alarms", `Open, ${open}`, now === "open"], ["/alarms?show=answered", "Answered", now === "answered"], ["/alarms?view=all", "All events", now === "all"]]} />;

export default function Alarms() {
  const url = useSearchParams(), { machines } = useShell(), all = url.get("view") === "all", show = url.get("show") === "answered" ? "answered" : "open", open = machines.reduce((n: number, m: Json) => n + m.alarms, 0);
  const { data, error } = useData(all ? null : `/alarms?show=${show}`, 20_000);
  if (all) return <All key={url.toString()} kind={url.get("kind") ?? ""} open={open} />;
  if (!data) return error ? <Trouble error={error} /> : <Loading />;
  return <Inbox key={show} d={data} show={show} open={open} />;
}

function All({ kind, open }: { kind: string; open: number }) {
  const [e, setE] = useState<Event | null>(null);
  return (
    <Page title="All events" lead="Every alarm, sensor problem and early warning of every machine, newest first." acts={<Views now="all" open={open} />}>
      <div className="master"><EventLog start={kind ? { kind } : undefined} picked={e?.key} pick={setE} high="calc(100vh - 250px)" /><Inspector e={e} /></div>
    </Page>
  );
}

function Inbox({ d, show, open }: { d: Json; show: string; open: number }) {
  const [hash, go] = useHash(""), [machine, setMachine] = useState(""), [q, setQ] = useState(""), router = useRouter(), place = useRef(0), about = d.about, words = q.trim().toLowerCase();
  const names = [...new Set(d.rows.map((a: Json) => a.machine))].sort() as string[], rows: Json[] = useMemo(() => d.rows.filter((a: Json) => (!machine || a.machine === machine) && (!words || `${a.machine} ${a.reasons.map((r: Json) => r.text).join(" ")} ${a.note ?? ""}`.toLowerCase().includes(words))), [d.rows, machine, words]);
  // when an answered alarm leaves the list, the one that takes its place opens
  let at = rows.findIndex((a) => String(a.id) === hash);
  if (at < 0) at = Math.min(place.current, rows.length - 1); else place.current = at;
  const id = at >= 0 ? rows[at].id : null, { data: one, error } = useData(id ? `/alarm/${id}` : null, 30_000);
  const cols: Col<Json>[] = [
    { key: "text", name: "Alarm", w: "minmax(200px, 1fr)", sort: (a) => a.reasons[0].text, cell: (a) => { const s = seen(a); return <span className="two-line"><b>{a.machine}</b><span title={sentence(a.reasons[0].text)}>{sentence(a.reasons[0].text)}</span><small className={s.bad ? "open-tag" : ""}>{s.text || "Not answered"}</small></span>; } },
    { key: "t", name: show === "answered" ? "When" : "Age", w: "92px", num: true, sort: (a) => a.start, cell: (a) => (show === "answered" ? stamp(wall(a.start)) : ago(a.end)) },
  ];
  return (
    <Page title="Alarms" lead={show === "open" && about && d.rows.length > 1 ? `${about.model ? `The most likely real ones are on top. The order was learned from ${about.answers} answers.` : `Alarms that go far over a limit, last long, or were often real before are on top. ${about.answers >= about.need ? `${about.answers} answers were not yet enough to do better than this rule.` : `After ${about.need} answers the app tries to learn a better order. So far there ${about.answers === 1 ? "is" : "are"} ${about.answers}.`}`} No alarm is ever hidden.` : undefined}
      acts={<Views now={show} open={open} />}>
      <div className={rows.length ? "master wide" : "panel flush"}><div className="log"><div className="bar"><input type="search" className="grow" placeholder="Search the words" aria-label="Search the words" value={q} onChange={(e) => setQ(e.target.value)} />{names.length > 1 && <select aria-label="Machine" value={machine} onChange={(e) => setMachine(e.target.value)}><option value="">All machines</option>{names.map((n) => <option key={n}>{n}</option>)}</select>}</div>
        <Grid label="Alarms" rows={rows} cols={cols} id={(a) => String(a.id)} picked={String(id)} tall={68} high="calc(100vh - 230px)" tone={(a) => (a.answer ? "" : "red")} pick={(a) => { if (innerWidth <= 1000) router.push(`/alarm?id=${a.id}`); else go(String(a.id)); }}
          empty={q || machine ? <><b>Nothing matches</b><p>Take a filter away.</p></> : show === "answered" ? <><b>No alarm has an answer yet</b><p>Answers appear here with their notes.</p></> : <><b>Nothing waits for you</b><p>Every healthy reading is inside its limits, or its alarm has an answer.</p></>} /></div>
        {rows.length > 0 && <div className="reader">{one && one.a.id === id ? <AlarmDetail key={id} d={one} level={2} /> : error ? <p className="problem">{error.text}</p> : <Loading />}</div>}</div>
    </Page>
  );
}
