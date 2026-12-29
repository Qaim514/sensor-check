"use client";
import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { Act, Field, Form, Loading, Page, Panel, Tabs, Trouble, useHash, useId_ } from "@/components/bits";
import { type Event, LocalLog } from "@/components/events";
import { Icon } from "@/components/icons";
import { Inspector } from "@/components/inspector";
import { Limits, Trust } from "@/components/parts";
import { type Focus, Recorder } from "@/components/recorder";
import { about, kinds } from "@/components/recording";
import { type Json, useData } from "@/lib/api";
import { lasts, many, stampYear } from "@/lib/format";
import { useRouter } from "next/navigation";

export default function Report() {
  const id = useId_();
  const { data, error } = useData(id ? `/run/${id}` : null);
  if (!data) return error || !id ? <Trouble error={error ?? { title: "Choose a report", text: "The address of this page has no report in it.", status: 404 }} /> : <Loading />;
  return <Sheet key={id} d={data} id={id!} />;
}

/** The findings of a file as events, on the clock of the file. */
function eventsOf(d: Json): Event[] {
  const ms = (ns: number) => ns / 1e6, { r } = d;
  return [
    ...r.messages.map((m: Json) => { const a = d.answers[m.key]; return { key: `alarm${m.key}`, id: m.key, kind: "alarm", sensor: m.reasons[0].sensor, text: m.reasons[0].text, start: ms(m.start), end: ms(m.end), answer: a?.answer, raw: { ...m, note: a?.note, parts: m.reasons.map((x: Json) => x.sensor) } }; }),
    ...r.faults.map((f: Json, i: number) => ({ key: `fault${i}`, id: i, kind: "fault", sensor: f.sensor, type: f.type, text: f.text, start: ms(f.began ?? f.start), end: ms(f.end), raw: { ...f, parts: undefined } })),
    ...(r.warnings ?? []).map((w: Json, i: number) => ({ key: `early${i}`, id: i, kind: "early", sensor: w.sensor, text: w.text, start: ms(w.start), end: ms(w.end ?? w.start), raw: w })),
  ].sort((x, y) => (y.kind === "alarm" ? 1 : 0) - (x.kind === "alarm" ? 1 : 0) || y.start - x.start) as Event[];
}

function Sheet({ d, id }: { d: Json; id: string }) {
  const router = useRouter(), { r, cfg, meta, strip } = d, base = `/run/${id}`, nm = r.messages.length, nf = r.faults.length, all = useMemo(() => eventsOf(d), [d]);
  const [focus, setFocus] = useState<Focus>(null), [key, setKey] = useState<string | null>(null), [tab, go] = useHash("events"), event = all.find((e) => e.key === key) ?? null;
  const units = about(r.sensors, cfg), done = d.answered.real + d.answered.false, kind = { faults: "fault", early: "early", alarms: "alarm" }[tab];
  const tabs = [{ key: "events", name: "Events", count: all.length }, { key: "trust", name: "Trust" }, { key: "limits", name: "Limits" }, ...(d.phase >= 2 && d.can_edit ? [{ key: "live", name: "Make it live" }] : [])], on = tabs.some((t) => t.key === tab) ? tab : "events";
  useEffect(() => { document.title = `${meta.name} | Sensor Check`; }, [meta.name]);
  return (
    <Page title={<>{meta.name} {meta.sample && <span className="tag">Invented data</span>}</>}
      lead={`${nm ? many(nm, "machine alarm") : "No machine alarms"} and ${nf ? many(nf, "sensor problem") : "no sensor problems"} in ${lasts((r.end - r.start) / 1e9)}. ${r.rows.toLocaleString("en")} rows checked, from ${stampYear(r.start / 1e6)} to ${stampYear(r.end / 1e6)}.`}
      acts={<>{d.can_edit && <Link className="button" href={`/report/setup?id=${id}`}><Icon name="settings" />Setup</Link>}<button type="button" className="button" onClick={() => print()}><Icon name="print" />Print</button>
        <a className="button" href={`/api/app${base}/machine-alarms.csv`} download><Icon name="download" />Alarms as CSV</a><a className="button" href={`/api/app${base}/sensor-problems.csv`} download><Icon name="download" />Problems as CSV</a></>}>
      <div className="stack">
        {r.simple_count > nm && <Versus simple={r.simple_count} ours={nm} />}
        <Recorder strip={strip} api={`/api/run/${id}/series`} units={units} kinds={kinds(r.sensors, cfg)} focus={focus} first={r.messages[0]?.reasons[0].sensor} fresh={d} />
        <div><Tabs label="About this report" tabs={tabs} now={on} go={go} />
          <div role="tabpanel">
            {on === "events" && <div className="master"><LocalLog key={kind ?? ""} all={all} sensors={r.sensors} units={units} picked={key} pick={(e) => setKey(e?.key ?? null)} start={kind ? { kind } : undefined} high="440px" /><Inspector e={event} units={units} show={setFocus} file={{ base, hints: event?.kind === "alarm" && d.can_edit ? d.hints[event.id] ?? [] : [] }} /></div>}
            {on === "trust" && <section className="panel"><Trust health={r.health} units={units} period="this period" /></section>}
            {on === "limits" && <section className="panel"><Limits sensors={r.sensors} states={d.states} limited={d.limited} cfg={cfg} base={base} none={d.no_limits} changes={d.changes} share={strip.share} utc learned={`Learned from ${stampYear(d.learn[0] / 1e6)} to ${stampYear(d.learn[1] / 1e6)}.`} /></section>}
            {on === "live" && <Panel title="Make this a live machine" hint="The setup, limits, answers and the readings from the normal period go with it. New readings can then arrive all day.">
              <Form to={`${base}/machine`} done="The machine is ready. Connect it next."><div className="fields"><Field label="Machine name"><input name="name" required maxLength={80} placeholder="Compressor 1" /></Field>
                <Field label="Type"><input name="type" list="types" maxLength={60} placeholder="Screw compressor" /></Field><datalist id="types">{d.types.map((t: string) => <option key={t} value={t} />)}</datalist></div>
                <div className="end"><button className="button main">Make the machine</button></div></Form></Panel>}
          </div></div>
        {nm > 0 && d.can_edit && <p className="hint noprint">{done ? `${done} of ${nm} alarms answered: ${d.answered.real} real, ${d.answered.false} false.` : "Choose an alarm in the table and say if it was real. A false alarm teaches the app a better limit."}</p>}
        {d.can_edit && <p className="noprint"><Act to={`${base}/delete`} gone={base} className="button small risk" ask={["Delete this report, and the copy of its file?", "Delete the report"]} done="Report deleted." after={() => router.push("/")}>Delete this report</Act></p>}
      </div>
    </Page>
  );
}

/** What the same readings would have done with one fixed limit for each sensor. */
function Versus({ simple, ours }: { simple: number; ours: number }) {
  const top = Math.max(simple, 1);
  return (
    <section className="panel versus" aria-label="Compared with simple limits">
      <p>One fixed limit for each sensor</p><div><i style={{ width: `${(100 * simple) / top}%` }} /></div><p className="v"><b>{simple.toLocaleString("en")}</b> {simple === 1 ? "alarm" : "alarms"}</p>
      <p>Sensor Check</p><div><i className="us" style={{ width: `${Math.max((100 * ours) / top, ours ? 0.6 : 0)}%` }} /></div><p className="v"><b>{ours}</b> {ours === 1 ? "alarm" : "alarms"}</p>
    </section>
  );
}
