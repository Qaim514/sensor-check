"use client";
import { Dialog, Field, Form, Loading, Page, Trouble } from "@/components/bits";
import { Icon } from "@/components/icons";
import { type Json, useData } from "@/lib/api";
import { many } from "@/lib/format";

const ROLES: [string, string, string][] = [["viewer", "Viewer", "Can look, and say that they have seen an alarm"], ["engineer", "Engineer", "Can also answer alarms, change limits and connect machines"], ["manager", "Manager", "Can also manage people, settings and connections"]];

function Role({ now }: { now: string }) {
  return <fieldset className="ticks full"><legend>Role</legend><div className="options">{ROLES.map(([k, t, s]) => <label className="option pick" key={k}><input type="radio" name="role" value={k} defaultChecked={k === now} /><span><b>{t}</b><small>{s}</small></span></label>)}</div></fieldset>;
}

export default function People() {
  const { data, error } = useData("/people");
  if (!data) return error ? <Trouble error={error} /> : <Loading />;
  const open = data.people.filter((p: Json) => p.active).length;
  return (
    <Page title="People" lead={`${many(open, "person", "people")} can log in.`} acts={<Dialog title="Add a person" className="button main" button={<><Icon name="plus" />Add a person</>}>{(close) => <Form to="/people" done="Account made." after={close}><div className="fields"><Field label="Name"><input name="name" required maxLength={60} /></Field><Field label="Email"><input name="email" type="email" required /></Field><span className="full"><Field label="First password" hint="At least 10 characters. Give it to them yourself. They can change it after they log in."><input name="password" type="password" autoComplete="new-password" minLength={10} required /></Field></span><Role now="viewer" /></div><div className="end"><button className="button main">Make the account</button></div></Form>}</Dialog>}>
      <div className="half roles">{ROLES.slice().reverse().map(([k, t, s]) => { const rows = data.people.filter((p: Json) => p.role === k); return (
        <section className="panel" key={k}><header><h2>{t}s</h2></header><p className="hint">{s}.</p>
          {rows.length ? <ul className="folk">{rows.map((p: Json) => <li key={p.id} className={p.active ? "" : "gone"}><div><b>{p.name}</b><small>{p.email}{!p.active && ", cannot log in"}</small></div>
            <Dialog title={p.name} className="button small" button="Change">{(close) => <Form to={`/people/${p.id}`} done="Account saved." after={close}><div className="fields"><Role now={p.role} /><label className="pick full"><input type="checkbox" name="active" value="yes" defaultChecked={p.active} /><span><b>Can log in</b><small>Clear this box when someone leaves. Their name stays in the history.</small></span></label>
              <span className="full"><Field label="New password" hint="Leave it empty to keep the current one."><input name="password" type="password" autoComplete="new-password" minLength={10} /></Field></span></div><div className="end"><button className="button main">Save</button></div></Form>}</Dialog></li>)}</ul> : <p>Nobody has this role.</p>}</section>); })}</div>
    </Page>
  );
}
