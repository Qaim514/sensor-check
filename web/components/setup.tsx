"use client";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import type { Json } from "@/lib/api";
import { lasts, plain, pretty } from "@/lib/format";
import { Field, Form, Page, Panel } from "./bits";
import { Icon } from "./icons";

const KINDS = [["value", "Measurement"], ["total", "Running total"], ["switch", "On or off"], ["ignore", "Ignore"]];
const Num = ({ name, v, label, hint }: { name: string; v: number | null | undefined; label?: string; hint?: string }) => <input name={name} inputMode="decimal" defaultValue={plain(v)} aria-label={label} placeholder={hint} />;

export function Setup({ d, back }: { d: Json; back: string }) {
  const { cfg, live, names, peek, phase } = d, router = useRouter();
  const [mode, setMode] = useState(cfg.state.mode), [kinds, setKinds] = useState<Record<string, string>>(() => Object.fromEntries(names.map((n: string) => [n, cfg.sensors[n].kind])));
  const [signal, setSignal] = useState(cfg.state.column ?? names[0]);
  const [pairs, setPairs] = useState<Json[]>(cfg.balances?.length ? cfg.balances : []);
  const meters = names.filter((n: string) => ["value", "total"].includes(kinds[n])), kw = cfg.power ?? {};
  const parts = [["time", live ? "Type" : "Time", live ? "Machines that share a setup" : "Which column has the clock"], ["state", "Machine state", "Off, idle or loaded"], ["sensors", "Sensors", `${names.length} columns`], ["normal", "Normal period", "What the limits are learned from"],
    ...(phase >= 3 ? [["extra", "Extra checks", "Expected values and meters"]] : [])];
  return (
    <Page title="Check the setup" over={<Link href={d.checked ? back : "/"}>{d.checked ? `Back to ${live ? d.meta.name : "the report"}` : "Back to the overview"}</Link>} lead={<>The app guessed all of this from <b>{d.meta.name}</b>. Correct what is wrong, because the results depend on it.</>}>
      <Form to={`${d.base}/setup`} done="Readings checked." after={() => router.push(back)}>
        <input type="hidden" name="more" value="1" />
        <div className="setup">
          <div className="stack">
            {live ? <Panel id="time" title="Machine type"><div className="fields"><Field label="Type" hint={`Machines of one type can share a setup. There is one reading about every ${lasts(cfg.interval_s)}.`}><input name="type" defaultValue={live.type} maxLength={60} placeholder="Screw compressor" /></Field></div></Panel>
              : <Panel id="time" title="Time"><div className="fields"><Field label="Time column" hint={peek[cfg.time_col] ? `Example: ${peek[cfg.time_col].split(", ")[0]}` : undefined}><select name="time_col" defaultValue={cfg.time_col}>{d.cols.map((c: string) => <option key={c}>{c}</option>)}</select></Field>
                <Field label="Date style" hint={`There is one reading about every ${lasts(cfg.interval_s)}.`}><select name="day_first" defaultValue={cfg.day_first === true ? "day" : cfg.day_first === false ? "month" : "auto"}><option value="auto">Work it out</option><option value="day">Day first, 31/12/2026</option><option value="month">Month first, 12/31/2026</option></select></Field></div></Panel>}

            <Panel id="state" title="What the machine is doing" hint="Normal values are different when a machine is off, idle or loaded. Knowing the state stops most false alarms.">
              <div className="options">
                <div className="option"><label className="pick"><input type="radio" name="state_mode" value="signal" checked={mode === "signal"} onChange={() => setMode("signal")} /><span><b>Work it out from one sensor</b><small>Motor current is the usual choice.</small></span></label>
                  {mode === "signal" && <><div className="fields"><Field label="Sensor"><select name="state_signal" value={signal} onChange={(e) => setSignal(e.target.value)}>{names.filter((n: string) => kinds[n] !== "ignore").map((n: string) => <option key={n}>{n}</option>)}</select></Field>
                    <Field label="Off below" unit={cfg.sensors[signal]?.unit || " "}><Num name="off_below" v={cfg.state.off_below} /></Field><Field label="Loaded above" unit={cfg.sensors[signal]?.unit || " "}><Num name="loaded_above" v={cfg.state.loaded_above} /></Field></div>
                    <div className="ladder" aria-hidden="true"><span style={{ background: "var(--off)" }}>Off</span><span style={{ background: "var(--idle)" }}>Idle</span><span className="full">Loaded</span></div></>}</div>
                <div className="option"><label className="pick"><input type="radio" name="state_mode" value="column" checked={mode === "column"} onChange={() => setMode("column")} /><span><b>A column says it</b><small>For example a column with the words run and stop.</small></span></label>
                  {mode === "column" && <div className="fields"><Field label="Column"><select name="state_column" defaultValue={cfg.state.column ?? undefined}>{names.map((n: string) => <option key={n}>{n}</option>)}</select></Field><Field label="Value that means off"><input name="off_value" defaultValue={cfg.state.off_value ?? ""} /></Field></div>}</div>
                <div className="option"><label className="pick"><input type="radio" name="state_mode" value="none" checked={mode === "none"} onChange={() => setMode("none")} /><span><b>I don’t know</b><small>The same limits then count all the time.</small></span></label></div>
              </div>
            </Panel>

            <Panel id="sensors" title="Sensors" hint="Lowest and highest possible mean what the sensor can truly measure, not what is normal. Leave them empty if you don’t know. “Same as” is for two sensors that should show the same value.">
              <div className="sensors">
                <div className="sensor titles" aria-hidden="true"><span>Column</span><span>Type</span><span>Unit</span><span>Lowest possible</span><span>Highest possible</span><span>Same as</span><span>0 means missing</span></div>
                {names.map((n: string, i: number) => { const s = cfg.sensors[n]; return (
                  <div className={`sensor ${kinds[n] === "ignore" ? "gone" : ""}`} key={n}>
                    <p><b>{pretty(n, s.unit)}</b><small>{peek[n] || n}</small></p>
                    <label><span className="mini">Type</span><select name={`kind_${i}`} aria-label={`Type of ${n}`} value={kinds[n]} onChange={(e) => setKinds((k) => ({ ...k, [n]: e.target.value }))}>{KINDS.map(([k, t]) => <option key={k} value={k}>{t}</option>)}</select></label>
                    <label><span className="mini">Unit</span><input name={`unit_${i}`} aria-label={`Unit of ${n}`} defaultValue={s.unit} /></label>
                    <label><span className="mini">Lowest possible</span><Num name={`min_${i}`} v={s.min} label={`Lowest possible ${n}`} /></label>
                    <label><span className="mini">Highest possible</span><Num name={`max_${i}`} v={s.max} label={`Highest possible ${n}`} /></label>
                    <label><span className="mini">Same as</span><select name={`with_${i}`} aria-label={`${n} should be the same as`} defaultValue={s.compare_with ?? ""}><option value="">Nothing</option>{names.filter((o: string) => o !== n).map((o: string) => <option key={o}>{o}</option>)}</select></label>
                    <label className="pick"><input type="checkbox" name={`zero_${i}`} value="1" defaultChecked={!!s.zero_missing} aria-label={`Zero means no reading for ${n}`} /><span className="mini">0 means missing</span></label>
                  </div>); })}
              </div>
            </Panel>

            <Panel id="normal" title="Normal period and timing" hint="Choose a time when the machine ran well. A problem inside it would be learned as normal.">
              <div className="fields">
                {live ? <Field label="Learn from the first" unit="days of readings"><Num name="learn_days" v={live.learn_days} /></Field> : <Field label="Learn from the first" unit="% of the file"><Num name="learn_pct" v={cfg.learn_pct} /></Field>}
                <Field label="Or from this moment"><input type="datetime-local" name="normal_from" defaultValue={d.normal[0]} /></Field><Field label="Until this moment"><input type="datetime-local" name="normal_to" defaultValue={d.normal[1]} /></Field>
                <Field label="A problem must last" unit="seconds" hint="Shorter moments raise no alarm."><Num name="hold_s" v={cfg.hold_s} /></Field>
                <Field label="Wait after the machine changes" unit="seconds" hint="Values need time to settle."><Num name="settle_s" v={cfg.settle_s} /></Field>
                <Field label="Join alarms closer than" unit="minutes" hint="So one problem is one message."><Num name="group_min" v={cfg.group_min} /></Field>
              </div>
              {d.checked && <label className="pick" style={{ marginTop: 16 }}><input type="checkbox" name="keep_limits" value="1" defaultChecked /><span><b>Keep the current limits</b><small>Clear this box to learn them again from the normal period.</small></span></label>}
            </Panel>

            {phase >= 3 && <Panel id="extra" title="Extra checks">
              <div className="stack">
                <label className="pick"><input type="checkbox" name="expected" value="1" defaultChecked={cfg.expected ?? true} /><span><b>Predict each sensor from the others</b><small>You get a message when they stop agreeing.</small></span></label>
                <div><h3>Meters that must add up</h3><p className="hint">Choose a main meter and every meter under it. You get a message when they no longer add up.</p></div>
                {pairs.map((b, i) => <div className="option" key={i}><div className="fields flat"><Field label="Main meter"><select name={`main_${i}`} value={b.main} onChange={(e) => setPairs((p) => p.map((x, j) => (j === i ? { ...x, main: e.target.value } : x)))}><option value="">None</option>{meters.map((n: string) => <option key={n}>{n}</option>)}</select></Field>
                  <Field label="Allowed difference" unit="%"><Num name={`allow_${i}`} v={b.allow_pct} /></Field>
                  <fieldset className="ticks full"><legend>Meters under it</legend><div>{meters.filter((n: string) => n !== b.main).map((n: string) => <label className="pick" key={n}><input type="checkbox" name={`subs_${i}`} value={n} defaultChecked={b.subs.includes(n)} /><span>{pretty(n, cfg.sensors[n].unit)}</span></label>)}</div></fieldset></div></div>)}
                <p><button type="button" className="button" disabled={meters.length < 2} onClick={() => setPairs((p) => [...p, { main: "", subs: [], allow_pct: 5 }])}><Icon name="plus" />Add a main meter</button></p>
                {phase >= 4 && <div><h3>Power, for the savings report</h3><p className="hint">Leave these empty when the machine has a kWh meter. Then the app works them out.</p><div className="fields"><Field label="While loaded" unit="kW"><Num name="kw_loaded" v={kw.loaded} /></Field><Field label="While idle" unit="kW"><Num name="kw_idle" v={kw.idle} /></Field></div></div>}
              </div></Panel>}
          </div>
          <aside><Panel title="On this page"><nav className="outline" aria-label="Parts of the setup">{parts.map(([k, t, s]) => <a key={k} href={`#${k}`}><span><b>{t}</b><small>{s}</small></span></a>)}</nav></Panel>
            <button className="button main big"><span className="idle-text">Check the readings</span><span className="busy-text">Checking the readings</span></button><p className="hint">{live ? "The newest readings are checked again at once." : "Every row is checked again. A large file can take a minute."}</p></aside>
        </div>
      </Form>
    </Page>
  );
}
