"use client";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Field, Form, Loading, Page, Panel, Trouble } from "@/components/bits";
import { type Json, useData } from "@/lib/api";
import { many } from "@/lib/format";

export default function New() {
  const { data, error } = useData("/machines/new"), [names, setNames] = useState(""), [from, setFrom] = useState(""), router = useRouter();
  if (!data) return error ? <Trouble error={error} /> : <Loading />;
  const n = new Set(names.split("\n").map((x) => x.trim()).filter(Boolean)).size;
  return (
    <Page title="Add machines" lead="Add one machine, or a whole row of the same type at once.">
      <div className="cols"><Panel><Form to="/machines/new" done={n > 1 ? `${n} machines added.` : "Machine added."} after={(a) => router.push(a.go ?? "/")}><div className="stack">
        <Field label="Names, one on each line"><textarea name="names" rows={5} required placeholder={"Compressor 1\nCompressor 2"} value={names} onChange={(e) => setNames(e.target.value)} /></Field>
        <div className="fields"><Field label="Type" hint="Machines of one type can share a setup."><input name="type" list="types" maxLength={60} placeholder="Screw compressor" /></Field><datalist id="types">{data.types.map((t: string) => <option key={t} value={t} />)}</datalist>
          <Field label="Learn what is normal for" unit="days" hint="Alarms begin after this time. Sensor problems show from the first hour."><input name="learn_days" inputMode="decimal" defaultValue="7" /></Field></div>
        {data.phase >= 3 && data.machines.length > 0 && <div className="option"><Field label="Copy the setup from"><select name="copy_from" value={from} onChange={(e) => setFrom(e.target.value)}><option value="">Nothing. Guess it from the first readings</option>{data.machines.map((m: Json) => <option key={m.id} value={m.id}>{m.name}{m.type && ` (${m.type})`}</option>)}</select></Field>
          {from && <label className="pick" style={{ marginTop: 12 }}><input type="checkbox" name="limits" value="1" /><span>Also use its limits until the new machine has learned its own</span></label>}</div>}</div>
        <div className="end"><button className="button main">{n > 1 ? `Add ${many(n, "machine")}` : "Add the machine"}</button></div></Form></Panel>
        <Panel title="What happens next"><ol className="chain"><li>You get a key for the machine<small> The gateway near it uses the key to send readings.</small></li><li>The app guesses the setup<small> It takes about half an hour of readings.</small></li><li>It learns what is normal<small> Broken sensors already show.</small></li><li>Alarms begin<small> The person on duty gets a message.</small></li></ol></Panel></div>
    </Page>
  );
}
