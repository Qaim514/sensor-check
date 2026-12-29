"use client";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Dialog, Form, Loading, Page, Trouble } from "@/components/bits";
import { Icon } from "@/components/icons";
import { TicketFields } from "@/components/parts";
import { type Json, useData } from "@/lib/api";
import { day, many, wall } from "@/lib/format";

const due = (d: string) => day(Date.parse(`${d}T00:00:00Z`));

export default function Tickets() {
  const { data, error } = useData("/tickets", 30_000), { data: done } = useData("/tickets?show=done", 30_000), router = useRouter(), [who, setWho] = useState("");
  if (!data) return error ? <Trouble error={error} /> : <Loading />;
  const all: Json[] = [...data.rows, ...(done?.rows ?? [])], owners = [...new Set(all.map((x) => x.owner).filter(Boolean))].sort() as string[], pick = (s: string) => all.filter((x) => x.status === s && (!who || x.owner === who));
  const late = data.rows.filter((x: Json) => x.due && x.due < data.today).length;
  const cols: [string, string, string][] = [["open", "Open", "Nothing is waiting."], ["doing", "In progress", "Nobody works on one now."], ["done", "Done", "Finished repairs appear here."]];
  return (
    <Page title="Repairs" lead={late ? `${many(late, "ticket")} should have been ready by now.` : data.rows.length ? `${many(data.rows.length, "ticket")} to do, none of them late.` : undefined}
      acts={<>{owners.length > 1 && <select aria-label="Owner" value={who} onChange={(e) => setWho(e.target.value)} style={{ width: "auto" }}><option value="">All owners</option>{owners.map((o) => <option key={o}>{o}</option>)}</select>}
        {data.can_edit && data.machines.length > 0 && <Dialog title="New repair ticket" className="button main" button={<><Icon name="plus" />New ticket</>}>{(close) => <Form to="/tickets" done="Ticket made." after={(a) => { close(); if (a.go) router.push(a.go); }}><TicketFields people={data.people} today={data.today} machines={data.machines} /><div className="end"><button className="button main">Make the ticket</button></div></Form>}</Dialog>}</>}>
      <div className="board">{cols.map(([key, name, none]) => { const rows = pick(key); return (
        <section key={key} aria-label={name}><h2>{name}<b>{rows.length}</b></h2>
          {rows.slice(0, 50).map((x) => <Link className="job" key={x.id} href={`/ticket?id=${x.id}`}><b>{x.title}</b><small><span>{x.machine}</span><span>{x.owner ?? "Nobody yet"}</span></small>
            {key === "done" ? <small><span>{x.result}</span><span>{x.stop_hours ? `${x.stop_hours} h of stop avoided` : x.closed ? day(wall(x.closed)) : ""}</span></small> : x.due && <small><span className={x.due < data.today ? "tag alarm" : ""}>{x.due < data.today ? `Late, was due ${due(x.due)}` : `Ready by ${due(x.due)}`}</span></small>}</Link>)}
          {!rows.length && <p className="hint pad">{none}</p>}{rows.length > 50 && <p className="hint pad">The newest 50 of {rows.length}.</p>}</section>); })}</div>
    </Page>
  );
}
