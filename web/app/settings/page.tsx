"use client";
import { Act, Dialog, Field, Form, Loading, Page, Panel, Trouble } from "@/components/bits";
import { Icon } from "@/components/icons";
import { type Json, useData } from "@/lib/api";
import { clockOf, plain } from "@/lib/format";

const RANK = ["", "First", "Second", "Third", "Fourth"];

export default function Settings() {
  const { data, error } = useData("/settings");
  if (!data) return error ? <Trouble error={error} /> : <Loading />;
  const s = data.site, days: string[] = data.day_names;
  return (
    <Page title="Settings">
      <div className="stack">
        <Form to="/settings" stay done="Settings saved." key={JSON.stringify(s)}><div className="stack">
          <div className={data.phase >= 4 ? "half" : "stack"}>
            <Panel title="Site and messages"><div className="fields"><span className="full"><Field label="Time zone" hint="Every time in the app is on this clock."><select name="tz" defaultValue={s.tz}>{data.zones.map((z: string) => <option key={z}>{z}</option>)}</select></Field></span>
              <Field label="Tell the next person after" unit="minutes" hint="Counted when nobody has said that they saw the alarm."><input name="escalate_min" inputMode="decimal" defaultValue={plain(s.escalate_min)} /></Field>
              <Field label="A machine is silent after" unit="minutes" hint="Then someone gets a message that no readings arrive."><input name="silent_min" inputMode="decimal" defaultValue={plain(s.silent_min)} /></Field></div></Panel>
            {data.phase >= 4 && <Panel title="Prices and working hours"><div className="fields three"><Field label="Currency"><input name="currency" maxLength={8} defaultValue={s.currency} placeholder="PKR" /></Field><Field label="Price of 1 kWh"><input name="price_kwh" inputMode="decimal" defaultValue={plain(s.price_kwh)} /></Field><Field label="One hour of stop costs"><input name="stop_cost" inputMode="decimal" defaultValue={plain(s.stop_cost)} /></Field></div>
              <div className="fields" style={{ marginTop: 16 }}><Days name="work_days" days={days} on={s.work_days} legend="Working days" /><Field label="Work begins"><input type="time" name="work_from" defaultValue={clockOf(s.work_from)} /></Field><Field label="Work ends"><input type="time" name="work_to" defaultValue={clockOf(s.work_to)} /></Field>
                <label className="pick full"><input type="checkbox" name="monthly_mail" value="1" defaultChecked={s.monthly_mail} /><span>Email the savings report to all managers at the start of each month</span></label></div></Panel>}
          </div>
          <div className="end" style={{ margin: 0 }}><button className="button main">Save the settings</button></div></div></Form>

        <Panel id="duty" title="Who is on duty" hint="The first person gets the message. If they do not react, the second gets it, and so on. When nobody is planned, the managers get it."
          side={<div className="acts"><Act to="/settings/test-mail" className="button" done="Test email sent. Look in your inbox.">Send me a test email</Act>
            <Dialog title="Add a turn" className="button main" button={<><Icon name="plus" />Add a turn</>}>{(close) => <Form to="/settings/duty" done="Turn added." after={close}><div className="fields"><Field label="Person"><select name="user">{data.people.map((p: Json) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></Field><Field label="Gets the message"><select name="step">{[1, 2, 3, 4].map((n) => <option key={n} value={n}>{RANK[n]}</option>)}</select></Field>
              <Days name="days" days={days} on="0123456" legend="Days" /><Field label="From"><input type="time" name="from" defaultValue="06:00" required /></Field><Field label="To"><input type="time" name="to" defaultValue="22:00" required /></Field><p className="hint full">Use the same time twice for the whole day. A turn may run past midnight.</p></div><div className="end"><button className="button main">Add the turn</button></div></Form>}</Dialog></div>}>
          {!data.mail && <p className="notice" style={{ marginBottom: 16 }}>Email is not set up, so alarm messages cannot be sent. Fill in the SMTP lines in the <code>.env</code> file and start the app again.</p>}
          {data.duty.length ? <Plan duty={data.duty} days={days} /> : <p>Nobody is planned, so every message goes to the managers.</p>}
        </Panel>
      </div>
    </Page>
  );
}

function Days({ name, days, on, legend }: { name: string; days: string[]; on: string; legend: string }) {
  return <fieldset className="ticks full"><legend>{legend}</legend><div className="daypick">{days.map((d, i) => <label key={d}><input className="sr" type="checkbox" name={name} value={i} defaultChecked={on.includes(String(i))} /><span>{d}</span></label>)}</div></fieldset>;
}

/** The week as a picture: one row for each turn. */
function Plan({ duty, days }: { duty: Json[]; days: string[] }) {
  const gaps = days.map((_, i) => covered(duty, i)).some((c) => !c);
  return (
    <>
      <div className="plan"><span />{days.map((d) => <span className="d" key={d}>{d}</span>)}
        {duty.map((t) => [
          <div className="p" key={`p${t.id}`}><span><b>{t.name}</b><small>{RANK[t.step]}{!t.active && ", cannot log in"}</small></span><Act to={`/settings/duty/${t.id}/delete`} className="quiet square" done="Turn removed." ask={[`Remove this turn of ${t.name}?`, "Remove the turn"]}><Icon name="close" /><span className="sr">Remove the turn of {t.name}</span></Act></div>,
          ...days.map((d, i) => <div className="c" key={`${t.id}${d}`} title={`${t.name}, ${d}, ${t.from_min === t.to_min ? "all day" : `${clockOf(t.from_min)} to ${clockOf(t.to_min)}`}`}>{pieces(t, i).map(([a, b], j) => <i key={j} className={`s${t.step}`} style={{ left: `${(100 * a) / 1440}%`, width: `${(100 * (b - a)) / 1440}%` }} />)}</div>)])}</div>
      <ul className="sr">{duty.map((t) => <li key={t.id}>{RANK[t.step]}: {t.name}, {[...t.days].map((x) => days[+x]).join(", ")}, {t.from_min === t.to_min ? "all day" : `${clockOf(t.from_min)} to ${clockOf(t.to_min)}`}</li>)}</ul>
      {gaps && <p className="hint" style={{ marginTop: 12 }}>There are hours with nobody planned. In those hours the managers get the message.</p>}
    </>
  );
}
/** The parts of one day that a turn covers, in minutes. A turn past midnight reaches into the next day. */
function pieces(t: Json, d: number): [number, number][] {
  const today = t.days.includes(String(d)), before = t.days.includes(String((d + 6) % 7));
  if (t.from_min === t.to_min) return [...(today ? [[t.from_min, 1440] as [number, number]] : []), ...(before && t.from_min ? [[0, t.to_min] as [number, number]] : [])];
  if (t.from_min < t.to_min) return today ? [[t.from_min, t.to_min]] : [];
  return [...(before ? [[0, t.to_min] as [number, number]] : []), ...(today ? [[t.from_min, 1440] as [number, number]] : [])];
}
function covered(duty: Json[], d: number) {
  let end = 0;
  for (const [a, b] of duty.filter((t) => t.active).flatMap((t) => pieces(t, d)).sort((x, y) => x[0] - y[0])) { if (a > end) return false; end = Math.max(end, b); }
  return end >= 1440;
}
