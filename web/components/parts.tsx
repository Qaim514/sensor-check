"use client";
import { type ReactNode, useRef, useState } from "react";
import { type Json, useData } from "@/lib/api";
import { many, num, plain, pretty, said, stampYear, stateName, wall } from "@/lib/format";
import { Act, Dialog, Empty, Field, Form, Loading, useShell } from "./bits";
import { Icon } from "./icons";
import { type Focus, recorderNames } from "./recorder";

export type Show = (f: Focus) => void;
const { ALL, SHARE } = recorderNames;
export const sentence = (text: string) => { const s = said(text); return /[.!?]$/.test(s) ? s : `${s}.`; };
export const isSilent = (a: Json) => (a.causes ?? []).some((c: Json) => c[2] === "silent");

/** A wrong value in a few words: "Motor current too high". */
export function wrong(p: Json): string {
  if (p.side === "silent" || p.sensor === ALL) return "No readings";
  return p.sensor === SHARE ? "Loaded too much" : `${pretty(p.sensor, p.unit)} too ${p.side === "below" ? "low" : "high"}`;
}
/** Only a machine alarm paints a machine red. Silence is a problem of the gateway. */
export const ill = (m: Json) => m.alarms > 0 && m.newest?.sensor !== ALL;
/** The name of a sensor inside a sentence. */
export const low = (name: string, unit = "") => { const p = name === SHARE ? "loaded time" : pretty(name, unit); return /^[A-Z][a-z]/.test(p) ? p.charAt(0).toLowerCase() + p.slice(1) : p; };

/* ---------------------------------------------------------------- real or false */

export function Verdict({ to, extra, now, silent, note, plain: bare }: { plain?: boolean; to: string; extra?: Record<string, string>; now?: string | null; silent?: boolean; note?: string | null }) {
  const word = { real: "Marked as a real problem.", false: "Marked as a false alarm.", clear: "Answer removed." } as Record<string, string>;
  const last = useRef("");
  return (
    <Form to={to} stay className="verdict" after={() => { dispatchEvent(new CustomEvent("tell", { detail: { text: word[last.current], bad: false } })); }} values={(f) => { for (const [k, v] of Object.entries(extra ?? {})) f.set(k, v); last.current = String(f.get("answer")); return f; }}>
      <div className="acts">
        <button className={now ? "button" : "button main"} name="answer" value="real" aria-pressed={now === "real"}><Icon name="repair" />Real problem</button>
        {!silent && <button className="button" name="answer" value="false" aria-pressed={now === "false"}><Icon name="wrong" />False alarm</button>}
        {!bare && <span className="note"><input name="note" placeholder="Note (optional)" aria-label="Note" maxLength={300} defaultValue={note ?? ""} /></span>}
        {now && <button className="text" name="answer" value="clear">Remove the answer</button>}
      </div>
    </Form>
  );
}

/** What a false alarm teaches: a better limit, or the reason why no limit is moved. */
export function Suggestion({ h, base, count }: { h: Json; base: string; count?: boolean }) {
  const what = h.sensor === SHARE ? "the loaded share" : `${said(pretty(h.sensor, h.unit)).toLowerCase()}${h.state !== "running" && h.state !== "any" ? ` while ${h.state}` : ""}`;
  if (h.blocked) return (
    <div className="suggest none"><p><b>The limit for {what} stays where it is.</b> {h.why === "leak" ? "The machine worked most of the hour, and that is how an air leak looks. A higher limit would hide the next leak." : "A new limit would also hide an alarm that was marked as real. A longer hold time in the setup may work better."}</p></div>
  );
  return (
    <div className="suggest"><p>{count && `From ${many(h.count, "false alarm")}: `}<b>{h.side === "above" ? "Raise the high" : "Lower the low"} limit for {what}</b> from <span className="v">{num(h.now)}</span> to <span className="v">{num(h.new)}</span> {h.unit}. Alarms like this one then stop.</p>
      <Act to={`${base}/approve`} values={{ sensor: h.sensor, state: h.state, side: h.side }} className="button main" done="New limit saved."><Icon name="check" />Approve the new limit</Act></div>
  );
}

/* ---------------------------------------------------------------- an alarm of a live machine */

export function seen(a: Json): { text: string; bad?: boolean } {
  if (a.answer) return { text: `${a.answer === "real" ? "Real problem" : "False alarm"}${a.answered_by ? `, says ${a.answered_by}` : ""}` };
  if (a.ack_by) return { text: `Seen by ${a.ack_by}` };
  if (a.page === "waiting") return { text: "Waiting for someone to see it" };
  if (a.page === "nobody") return { text: "Nobody has reacted", bad: true };
  return { text: "" };
}

/** A repair ticket for one machine, asked for on the spot. */
export function AskRepair({ machine, title, className = "button", children }: { machine: number; title: string; className?: string; children: ReactNode }) {
  return <Dialog title="New repair ticket" className={className} button={children}>{(close) => <RepairForm machine={machine} title={title} close={close} />}</Dialog>;
}
function RepairForm({ machine, title, close }: { machine: number; title: string; close: () => void }) {
  const { data } = useData("/tickets");
  if (!data) return <Loading />;
  return <Form to="/tickets" stay done="Repair ticket made." after={close}><input type="hidden" name="machine" value={machine} /><TicketFields people={data.people} today={data.today} title={title} /><div className="end"><button className="button main"><Icon name="repair" />Make the ticket</button></div></Form>;
}

export function TicketFields({ people, today, machines, title }: { people: Json[]; today: string; machines?: Json[]; title?: string }) {
  return (
    <div className="fields">
      <span className="full"><Field label="What needs to be done"><input name="title" required maxLength={200} defaultValue={title} placeholder="Check the motor and its load" /></Field></span>
      {machines && <Field label="Machine"><select name="machine">{machines.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}</select></Field>}
      <Field label="Owner"><select name="owner"><option value="">Nobody yet</option>{people.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></Field>
      <Field label="Ready by"><input type="date" name="due" min={today} /></Field>
    </div>
  );
}

/* ---------------------------------------------------------------- trust */

export function Trust({ health, units, period }: { health: Json[]; units: Record<string, string>; period: string }) {
  const rows = [...health].sort((a, b) => a.trusted - b.trusted);
  if (!rows.length) return <Empty title="Nothing to show yet"><p>This needs a day of readings.</p></Empty>;
  return (
    <div className="stack"><p className="hint">The share of {period} in which each sensor could be trusted. The worst one is on top. The violet part was left out of the alarms.</p>
      <div className="trust">{rows.map((h) => { const t = Math.max(0, h.trusted); return [
        <span key="n">{pretty(h.sensor, units[h.sensor])}</span>, <span key="m" className="meter" aria-hidden="true"><i style={{ width: `${t}%` }} /></span>, <b key="v" className="v">{t >= 99.95 ? "100" : t.toFixed(1)}%</b>]; })}</div></div>
  );
}

/* ---------------------------------------------------------------- limits */

export function Limits({ sensors, states, limited, cfg, base, learned, none, changes, share, utc }: {
  sensors: string[]; states: string[]; limited: string[]; cfg: Json; base: string; learned: ReactNode; none: string[]; changes: Json[]; share: boolean; utc?: boolean;
}) {
  const { can_edit } = useShell();
  const [touched, setTouched] = useState<Set<string>>(new Set());
  const mark = (e: React.ChangeEvent<HTMLInputElement>) => { const { name, value, defaultValue } = e.target; setTouched((t) => { const s = new Set(t); if (value === defaultValue) s.delete(name); else s.add(name); return s; }); };
  const cell = (name: string, v: number | null | undefined, label: string) => <input name={name} inputMode="decimal" defaultValue={plain(v)} aria-label={label} className={touched.has(name) ? "new" : ""} onChange={mark} readOnly={!can_edit} />;
  if (!limited.length) return <Empty title="There are no limits"><p>Limits belong to measurements. None of these columns is one.</p></Empty>;
  return (
    <div className="stack">
      <p className="hint">{learned} An empty box means no limit.{none.length > 0 && ` The machine was ${none.join(" or ")} too few times in the normal period to learn a fair limit, so those are empty.`}</p>
      <Form to={`${base}/limits`} stay done="Limits saved." after={() => setTouched(new Set())} key={JSON.stringify(limited.map((c) => cfg.sensors[c].limits)) + cfg.share?.limit}>
        <div className="scroll"><table className="limits"><thead><tr><th>Sensor</th>{states.map((s) => <th key={s}>{stateName(s, states.length === 1)}</th>)}</tr></thead>
          <tbody>{sensors.map((c, i) => limited.includes(c) && <tr key={c}><th scope="row">{pretty(c, cfg.sensors[c].unit)}<small>{cfg.sensors[c].unit}</small></th>
            {states.map((s, j) => { const p = cfg.sensors[c].limits[s] ?? [null, null]; return <td key={s}><span className="pair">{cell(`lo_${i}_${j}`, p[0], `${c}, ${s}, low`)} to {cell(`hi_${i}_${j}`, p[1], `${c}, ${s}, high`)}</span></td>; })}</tr>)}</tbody></table></div>
        {(share || cfg.share?.limit !== null && cfg.share?.limit !== undefined) && <label className="share-limit"><span>Alarm when the machine is loaded for more than</span> <span className="with-unit">{cell("share", cfg.share.limit, "Loaded share limit")}<i>% of an hour</i></span><small>A compressor that is loaded more than usual often has an air leak.</small></label>}
        {can_edit && <div className="end"><button className="button main" disabled={!touched.size}>{touched.size ? `Save ${many(touched.size, "change")} and check again` : "Change a limit to save it"}</button></div>}
      </Form>
      {changes.length > 0 && <div><h3>What was changed</h3><ul className="changes">{[...changes].reverse().map((x, i) => {
        const t = utc ? wall(x.at * 1000) : x.at * 1000;
        return <li key={i}>{x.sensor === SHARE ? "Loaded share" : pretty(x.sensor, x.unit)}{!["any", "running"].includes(x.state) && ` while ${x.state}`}, {x.side === "above" ? "high" : "low"} limit: <span className="v">{num(x.from) || "none"}</span> to <span className="v">{num(x.to) || "none"}</span> {x.unit}<small> {x.why.includes("answers") ? "Approved" : "Edited"} by {x.who}, {stampYear(t)}{x.why.includes("answers") ? ", after false alarms" : ""}</small></li>;
      })}</ul></div>}
    </div>
  );
}
