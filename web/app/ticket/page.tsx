"use client";
import Link from "next/link";
import { useState } from "react";
import { Field, Form, Loading, Page, Panel, Trouble, useId_ } from "@/components/bits";
import { type Json, useData } from "@/lib/api";
import { plain, stamp, wall } from "@/lib/format";

export default function Page_() {
  const id = useId_(), { data, error } = useData(id ? `/ticket/${id}` : null);
  if (!data) return error || !id ? <Trouble error={error ?? { title: "Choose a ticket", text: "The address of this page has no ticket in it.", status: 404 }} /> : <Loading />;
  return <Ticket key={JSON.stringify(data.x)} d={data} />;
}

function Ticket({ d }: { d: Json }) {
  const { x } = d, [status, setStatus] = useState(x.status);
  return (
    <Page title={x.title} over={<><Link href="/tickets">All repairs</Link><Link href={`/machine?id=${x.machine_id}`}>{x.machine}</Link>{x.alarm_id && <Link href={`/alarm?id=${x.alarm_id}`}>The alarm behind it</Link>}</>}>
      <div className="cols">
        <Panel><Form to={`/ticket/${x.id}`} stay done="Ticket saved."><fieldset className="bare" disabled={!d.can_edit}>
          <div className="switch steps3" role="radiogroup" aria-label="Status">{Object.entries(d.status as Record<string, string>).map(([k, t]) => <label key={k} aria-current={status === k ? "true" : undefined}><input className="sr" type="radio" name="status" value={k} checked={status === k} onChange={() => setStatus(k)} />{t}</label>)}</div>
          <div className="fields"><span className="full"><Field label="What needs to be done"><input name="title" required maxLength={200} defaultValue={x.title} /></Field></span>
            <Field label="Owner"><select name="owner" defaultValue={x.owner_id ?? ""}><option value="">Nobody yet</option>{x.owner_id && !d.people.some((p: Json) => p.id === x.owner_id) && <option value={x.owner_id}>The owner before (account closed)</option>}{d.people.map((p: Json) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></Field><Field label="Ready by"><input type="date" name="due" defaultValue={x.due ?? ""} /></Field>
            <span className="full"><Field label={status === "done" ? "What was found or done (needed to close the ticket)" : "What was found or done"}><textarea name="result" rows={4} maxLength={2000} required={status === "done"} defaultValue={x.result ?? ""} /></Field></span>
            <span className="full"><Field label="Hours of stop avoided" unit="hours" hint="Only fill this in when the machine would have stopped without this repair. The savings report counts it."><input name="stop_hours" inputMode="decimal" defaultValue={plain(x.stop_hours)} /></Field></span></div>
          {d.can_edit && <div className="end"><button className="button main">{status === "done" && x.status !== "done" ? "Save and close the ticket" : "Save"}</button></div>}</fieldset></Form></Panel>
        <Panel title="What happened"><ul className="chain">{d.log.map((l: Json) => <li key={l.id}><b>{l.action}</b>{l.detail && l.detail !== x.title ? `: ${l.detail}` : ""}<small> {l.who}, {stamp(wall(l.at))}</small></li>)}</ul></Panel>
      </div>
    </Page>
  );
}
