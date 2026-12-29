"use client";
import Link from "next/link";
import type { Json } from "@/lib/api";
import { lasts, span } from "@/lib/format";
import { useShell } from "./bits";
import { type Event, KIND, sayEvent } from "./events";
import { Icon } from "./icons";
import { AskRepair, Suggestion, Verdict, isSilent, low, seen, sentence } from "./parts";
import { type Focus, recorderNames } from "./recorder";

/** The event that is chosen in a list: what it was, and what you can do about it. */
export function Inspector({ e, units, show, file, close }: { e: Event | null; units?: Record<string, string>; show?: (f: Focus) => void; file?: { base: string; hints: Json[] }; close?: () => void }) {
  const { fault_names, can_edit, phase } = useShell();
  if (!e) return <aside className="inspect"><h3>Nothing chosen</h3><p className="hint">Choose a row to see all of it, and to answer an alarm.</p></aside>;
  const a = e.raw, unit = units?.[e.sensor] ?? "", alarm = e.kind === "alarm", silent = alarm ? isSilent(a) : e.sensor === recorderNames.ALL, who = alarm && !file ? seen(a) : null;
  const words = alarm ? (a.reasons as Json[]).map((r) => sentence(r.text)) : [sentence(sayEvent(e, unit))];
  return (
    <aside className="inspect" aria-label="The chosen event">
      <header><span className={`kind ${e.kind}`}><Icon name={silent ? "silent" : alarm ? "alarm" : e.kind === "early" ? "early" : "fault"} />{e.kind === "fault" && e.type ? fault_names[e.type] : KIND[e.kind]}</span>{close && <button type="button" className="square" aria-label="Close" onClick={close}><Icon name="close" /></button>}</header>
      <p className="say">{words[0]}</p>{words.slice(1, 5).map((w, i) => <p key={i}>{w}</p>)}
      <dl className="facts">{e.machine && <><dt>Machine</dt><dd><Link href={`/machine?id=${e.machine_id}`}>{e.machine}</Link></dd></>}<dt>When</dt><dd>{e.end - e.start > 60_000 ? span(e.start, e.end) : span(e.start, e.start + 1)}{e.end - e.start > 60_000 && `, ${lasts((e.end - e.start) / 1000)}`}</dd>
        {who?.text && <><dt>Answer</dt><dd className={who.bad ? "open-tag" : ""}>{who.text}</dd></>}{file && alarm && e.answer && <><dt>Answer</dt><dd>{e.answer === "real" ? "Real problem" : "False alarm"}</dd></>}{a.note && <><dt>Note</dt><dd>{a.note}</dd></>}</dl>
      {e.kind === "fault" && <p className="hint">{["balance", "expected"].includes(e.type ?? "") ? "This is only advice, so it never holds an alarm back." : silent ? "No reading came in, so nobody could watch the machine." : "Readings from this time raised no machine alarm. Check the sensor and its wiring."}</p>}
      <div className="acts">{show && !(alarm && silent) && <button type="button" className="button" onClick={() => show({ s: alarm ? a.reasons[0].sensor : e.sensor, a: e.start, b: e.end })}><Icon name="chart" />Show on the chart</button>}
        {!show && e.machine_id && <Link className="button" href={`/machine?id=${e.machine_id}&s=${encodeURIComponent(alarm ? a.reasons[0].sensor : e.sensor)}&from=${Math.round(e.start)}&to=${Math.round(e.end)}`}><Icon name="chart" />Show on the chart</Link>}
        {alarm && !file && <Link className="button" href={`/alarm?id=${e.id}`}>Open the alarm</Link>}
        {e.kind === "fault" && phase >= 4 && can_edit && e.machine_id && <AskRepair machine={e.machine_id} title={silent ? "Check the gateway and its network" : `Check the sensor for ${low(e.sensor, unit)}`}><Icon name="repair" />Ask for a repair</AskRepair>}</div>
      {alarm && can_edit && <div><h3>Was this a real problem?</h3><p className="hint" style={{ marginBottom: 8 }}>A false alarm teaches the app a better limit.</p>
        {file ? <Verdict key={`${e.key}${e.answer}`} to={`${file.base}/answer`} extra={{ key: String(e.id) }} now={e.answer} note={a.note} /> : <Verdict key={`${e.key}${e.answer}`} to={`/alarm/${e.id}/answer`} now={e.answer} silent={silent} note={a.note} />}</div>}
      {file?.hints.map((h) => <Suggestion key={h.sensor + h.state + h.side} h={h} base={file.base} />)}
    </aside>
  );
}
