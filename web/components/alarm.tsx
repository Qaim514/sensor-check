"use client";
import Link from "next/link";
import { useMemo } from "react";
import type { Json } from "@/lib/api";
import { lasts, now, span, stamp, wall } from "@/lib/format";
import { Act, Form, Panel, useShell } from "./bits";
import { Icon } from "./icons";
import { TicketFields, Verdict, isSilent, seen, sentence } from "./parts";
import { Recorder, type Strip } from "./recorder";

/** Everything about one alarm: what happened, what to do, and who knows. */
export function AlarmDetail({ d, level = 1 }: { d: Json; level?: 1 | 2 }) {
  const { a, sent, people, today, can_edit, phase } = d, { machines } = useShell(), silent = isSilent(a), A = wall(a.start), B = wall(a.end), H = level === 1 ? "h1" : "h2";
  const state = seen(a), key = JSON.stringify(a.parts);
  const { strip, units, lanes } = useMemo(() => {
    const parts: Json[] = JSON.parse(key).filter((p: Json) => p.side !== "silent"), pad = Math.max((B - A) * 1.2, 90 * 60_000);
    const alarms = parts.map((p) => ({ s: p.sensor, a: wall(p.start / 1e6), b: wall(p.end / 1e6), x: a.reasons.find((r: Json) => r.sensor === p.sensor)?.text ?? "" }));
    const lanes = [...new Set(alarms.map((m) => m.s))].slice(0, 6);
    return { strip: { start: A - pad, end: Math.max(B, Math.min(B + pad, wall(now()))), learn0: 0, learn: 0, rows: lanes, share: false, faults: [], alarms } as Strip, units: Object.fromEntries(parts.map((p) => [p.sensor, p.unit])), lanes };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, A, B]);
  return (
    <div className="stack detail">
      <header><p className="over"><Link href={`/machine?id=${a.machine_id}`}>{a.machine}</Link><span>{span(A, B)}</span>{B - A > 60_000 && <span>{lasts((B - A) / 1000)}</span>}{state.text && <span className={`tag ${state.bad ? "alarm" : ""}`}>{state.text}</span>}</p>
        <H>{sentence(a.reasons[0].text)}</H>{a.reasons.slice(1).map((x: Json, i: number) => <p key={i} className="lead">{sentence(x.text)}</p>)}</header>
      {lanes.length > 0 && machines && <Recorder key={a.id} strip={strip} api={`/api/machine/${a.machine_id}/series?days=1`} units={units} lanes={lanes.map(String)} exact />}
      {silent && <p className="notice">No readings came in, so there is no strip to show. Check the gateway, its power and its network. Sensor problems of this machine are on <Link href={`/machine?id=${a.machine_id}#faults`}>its page</Link>.</p>}
      <div className="half">
        <Panel title="1. Say that you have seen it" hint="This stops the messages to other people.">
          {a.ack_by ? <p>Seen by <b>{a.ack_by}</b>, {stamp(wall(a.ack_at))}.</p> : a.imported ? <p>Found in old readings, so nobody was told.</p> : <Act to={`/alarm/${a.id}/ack`} className="button main" done="Marked as seen. Nobody else gets a message."><Icon name="seen" />I have seen this</Act>}
          <ul className="chain" style={{ marginTop: 16 }}>{sent.map((s: Json) => <li key={s.id} className={s.ok ? "" : "bad"}>{s.to}<small> {stamp(wall(s.at))}, {s.ok ? "sent" : `not sent. ${s.error}`}</small></li>)}</ul>
          {!sent.length && !a.imported && <p className="hint">No message was sent yet.</p>}
        </Panel>
        <Panel title="2. Was it real?" hint="Your answer teaches the app better limits.">
          {a.answer && <p><b>{a.answer === "real" ? "Real problem" : "False alarm"}</b>{a.answered_by && `, says ${a.answered_by}`}{a.answered_at && `, ${stamp(wall(a.answered_at))}`}.{a.note && ` ${a.note}`}</p>}
          {can_edit ? <Verdict key={a.answer ?? "none"} to={`/alarm/${a.id}/answer`} now={a.answer} silent={silent} note={a.note} /> : !a.answer && <p>No answer yet. An engineer or manager can give one.</p>}
        </Panel>
      </div>
      {phase >= 4 && <Panel title="3. Get it repaired">{a.ticket ? <p><Link className="button" href={`/ticket?id=${a.ticket}`}>Open the repair ticket</Link></p> : can_edit ? <Form to="/tickets" done="Ticket made."><input type="hidden" name="machine" value={a.machine_id} /><input type="hidden" name="alarm_id" value={a.id} /><TicketFields people={people} today={today} /><div className="end"><button className="button main"><Icon name="repair" />Make a ticket</button></div></Form> : <p>There is no ticket.</p>}</Panel>}
    </div>
  );
}
