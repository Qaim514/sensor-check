"use client";
import { useState } from "react";
import { Act, Copy, Dialog, Empty, Field, Form, Loading, Page, Panel, Trouble } from "@/components/bits";
import { Icon } from "@/components/icons";
import { type Json, useData } from "@/lib/api";
import { ago, stamp, wall } from "@/lib/format";

export default function Connections() {
  const { data, error } = useData("/connections"), [key, setKey] = useState<string | null>(null);
  if (!data) return error ? <Trouble error={error} /> : <Loading />;
  const events: Record<string, string> = data.events, scopes: Record<string, string> = data.scopes;
  return (
    <Page title="Connections" lead="Readings come in with a key. Alarms and tickets go out to your other systems.">
      <div className="stack">
        {key && <div className="key-box" role="status"><b>The new key. Copy it now, because it is not shown again.</b><code className="key-text">{key}</code><Copy text={key} label="Copy the key" /></div>}
        <Panel title="Keys, for systems that ask" hint="Another system sends a key with every request. A key can only do the one thing you choose."
          side={<Dialog title="New key" button={<><Icon name="plus" />New key</>}>{(close) => <Form to="/connections/key" stay after={(a) => { setKey(a.data.new_key); close(); scrollTo(0, 0); }}><div className="fields"><span className="full"><Field label="Name"><input name="name" required maxLength={60} placeholder="Maintenance software" /></Field></span>
            <fieldset className="ticks full"><legend>What it may do</legend><div className="options">{Object.entries(scopes).map(([k, t], i) => <label className="option pick" key={k}><input type="radio" name="scope" value={k} defaultChecked={!i} /><span><b>{t}</b></span></label>)}</div></fieldset>
            <span className="full"><Field label="For"><select name="machine"><option value="">All machines</option>{data.machines.map((m: Json) => <option key={m.id} value={m.id}>{m.name}</option>)}</select></Field></span></div><div className="end"><button className="button main">Make the key</button></div></Form>}</Dialog>}>
          {data.keys.length ? <div className="scroll"><table><thead><tr><th>Name</th><th>May</th><th>Machine</th><th>Ends with</th><th>Last used</th><th><span className="sr">Close</span></th></tr></thead><tbody>{data.keys.map((k: Json) => <tr key={k.id}><td><b>{k.name}</b></td><td>{scopes[k.scope]}</td><td>{k.machine ?? "All"}</td><td><code>{k.hint}</code></td><td className="t">{ago(k.used)}</td><td className="n"><Act to={`/connections/key/${k.id}/close`} className="button small risk" ask={[`Close the key ${k.name}? The system that uses it stops working.`, "Close the key"]} done="Key closed.">Close</Act></td></tr>)}</tbody></table></div>
            : <Empty title="There are no keys yet"><p>Every machine gets its own key on its connection page. Make one here for other software.</p></Empty>}</Panel>
        <Panel title="Messages to other systems" hint={<>When something happens, Sensor Check sends JSON to an address. Every message is signed with the secret, in the header <code>X-Sensor-Check-Signature</code>.</>}
          side={<Dialog title="New address" button={<><Icon name="plus" />New address</>}>{(close) => <Form to="/connections/hook" done="Address added." after={close}><div className="fields"><Field label="Name"><input name="name" required maxLength={60} /></Field><Field label="Address"><input name="url" type="url" required placeholder="https://" /></Field>
            <fieldset className="ticks full"><legend>Send when there is a</legend><div>{Object.entries(events).map(([k, t]) => <label className="pick" key={k}><input type="checkbox" name="events" value={k} /><span>{t}</span></label>)}</div></fieldset></div><div className="end"><button className="button main">Add the address</button></div></Form>}</Dialog>}>
          {data.hooks.length ? <div className="scroll"><table><thead><tr><th>Name</th><th>Address</th><th>Sends</th><th>Secret</th><th><span className="sr">Close</span></th></tr></thead><tbody>{data.hooks.map((h: Json) => <tr key={h.id}><td><b>{h.name}</b></td><td className="long">{h.url}</td><td>{h.events.split(",").map((e: string) => events[e]).join(", ")}</td><td><details><summary>Show</summary><code>{h.secret}</code></details></td><td className="n"><Act to={`/connections/hook/${h.id}/close`} className="button small risk" ask={[`Stop sending to ${h.name}?`, "Stop sending"]} done="Address removed.">Close</Act></td></tr>)}</tbody></table></div>
            : <Empty title="Nothing is sent out yet"><p>Maintenance software and chat apps can receive these messages.</p></Empty>}
          {data.failed.length > 0 && <><h3 style={{ marginTop: 20 }}>Messages that failed</h3><ul className="changes">{data.failed.map((f: Json, i: number) => <li key={i}>{events[f.event]}: {f.error}<small> {stamp(wall(f.at))}. {f.done ? "Given up." : "It will be tried again."}</small></li>)}</ul></>}</Panel>
      </div>
    </Page>
  );
}
