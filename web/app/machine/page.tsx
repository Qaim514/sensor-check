"use client";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import { Act, Links, Loading, Page, Since, Tabs, Trouble, status, useHash, useId_, useShell } from "@/components/bits";
import { type Event, EventLog } from "@/components/events";
import { Icon } from "@/components/icons";
import { Inspector } from "@/components/inspector";
import { Limits, Suggestion, Trust } from "@/components/parts";
import { type Focus, Recorder } from "@/components/recorder";
import { about, kinds } from "@/components/recording";
import { Scheme, shapeOf } from "@/components/scheme";
import { Values, rowsOf } from "@/components/values";
import { type Json, useData } from "@/lib/api";
import { ago, many, num, stampYear, stateName, wall } from "@/lib/format";

export default function Machine() {
  const id = useId_(), days = useSearchParams().get("days") ?? "1";
  const { data, error } = useData(id ? `/machine/${id}?days=${encodeURIComponent(days)}` : null, 30_000);
  if (!id) return <Trouble error={{ title: "Choose a machine", text: "The address of this page has no machine in it.", status: 404 }} />;
  if (!data) return error ? <Trouble error={error} /> : <Loading />;
  return data.page === "machine_wait" ? <Waiting d={data} /> : <Live key={`${id}/${data.days}`} d={data} id={id} />;
}

function Waiting({ d }: { d: Json }) {
  const m = d.m;
  return (
    <Page title={m.name} lead={m.last_t ? `Readings are arriving, the last one ${ago(m.last_t)}. The app needs about half an hour of them to guess the setup.` : "No readings have arrived yet. This page changes by itself when the first ones come in."}
      acts={d.is_manager && <Remove m={m} />}>
      <div className="waiting"><div>
        <ol className="chain wait"><li>The machine was added</li><li className={m.last_t ? "" : "todo"}>{m.last_t ? "The first readings arrived" : "The gateway sends the first readings"}</li><li className="todo">The app guesses the setup, after half an hour of readings</li><li className="todo">It learns what is normal, for {num(m.learn_days)} days</li><li className="todo">Alarms begin</li></ol>
        {d.can_edit && !m.last_t && <Link className="button main" href={`/machine/connect?id=${m.id}`}><Icon name="connections" />Connect it</Link>}</div>
        <Scheme shape={shapeOf(m)} pins={[]} bad={new Set()} label={`Flow diagram of ${m.name}`} /></div>
    </Page>
  );
}

function Remove({ m }: { m: Json }) {
  const router = useRouter();
  return <Act to={`/machine/${m.id}/remove`} gone={`/machine/${m.id}`} className="button small risk" ask={[`Remove ${m.name} from the app? Its readings stay in the database.`, "Remove the machine"]} done={`${m.name} was removed.`} after={() => router.push("/")}>Remove this machine</Act>;
}

function sentence(m: Json, cfg: Json) {
  const st = m.status || "waiting";
  if (st.startsWith("error")) return <>The checks have stopped. {st.slice(7)}</>;
  if (st === "silent") return <>No readings since {stampYear(wall(m.last_t))}. Nobody is watching this machine.</>;
  if (st === "late") return <>Readings arrive, but the newest one says {stampYear(wall(m.last_t))}. The gateway is catching up, or its clock or time zone is wrong. Until this is right, nobody gets alarm messages for this machine.</>;
  if (st === "learning") return <>Learning what is normal, day {num(Math.min((m.last_t - m.first_t) / 864e5, m.learn_days))} of {num(m.learn_days)}. {cfg.copied_limits ? "Alarms use copied limits until then." : "Alarms begin after that. Sensor problems already show."}</>;
  if (st === "waiting") return <>Waiting for the first live reading. What you see comes from the file.</>;
  return <>Last reading <Since t={m.last_t} />, checked {ago(m.checked)}.</>;
}

const DAY = 86_400_000;

function Live({ d, id }: { d: Json; id: string }) {
  const { fault_names } = useShell(), url = useSearchParams(), router = useRouter(), { m, cfg, strip } = d, base = `/machine/${id}`;
  const from = +(url.get("from") ?? 0), to = +(url.get("to") ?? 0), first = url.get("s"), edge = strip.start - 60_000;
  const [focus, setFocus] = useState<Focus>(null), [want, setWant] = useState<{ s: string } | null>(null), [event, setEvent] = useState<Event | null>(null);
  const [tab, go] = useHash("events"), units = about(d.names, cfg), rows = useMemo(() => rowsOf(d, fault_names), [d, fault_names]);
  /** An event outside the period on the page needs a longer period. */
  const show = (f: Focus) => { if (!f) return; if (f.a >= edge) return setFocus({ ...f }); router.push(`/machine?id=${id}&days=${reach(f.a)}&s=${encodeURIComponent(f.s)}&from=${Math.round(f.a)}&to=${Math.round(f.b)}`); };
  const reach = (t: number) => Object.keys(d.ranges).map(Number).sort((a, b) => a - b).find((n) => n * DAY >= strip.end - t) ?? 365;
  const short = from > 0 && from < edge && reach(from) !== d.days;
  useEffect(() => { if (short) router.replace(`/machine?id=${id}&days=${reach(from)}&s=${encodeURIComponent(first ?? "")}&from=${from}&to=${to}`); else if (from && first) setFocus({ s: first, a: Math.max(from, strip.start), b: Math.max(to, from) }); }, [short, from, to, first]); // eslint-disable-line react-hooks/exhaustive-deps
  const kind = { faults: "fault", early: "early", alarms: "alarm" }[tab], tabs = [{ key: "events", name: "Events" }, { key: "now", name: "Readings now" }, { key: "trust", name: "Trust" }, ...(m.normal_from !== null ? [{ key: "limits", name: "Limits" }] : [])];
  const on = tabs.some((t) => t.key === tab) ? tab : "events", state = m.summary?.state, s = status(m.status), bad = new Set(rows.filter((r) => r.tone === "red").map((r) => r.part));
  return (
    <Page title={m.name} lead={<>{m.type && <>{m.type}. </>}{sentence(m, cfg)}</>}
      acts={<>{state && state !== "unknown" && s.tone === "on" && <span className={`state ${state}`}>{stateName(state)}</span>}<Links label="Period" items={Object.entries(d.ranges as Record<string, string>).map(([k, name]) => [`/machine?id=${id}&days=${k}`, name, +k === d.days])} />
        {d.can_edit && <><Link className="button" href={`/machine/setup?id=${id}`}><Icon name="settings" />Setup</Link><Link className="button" href={`/machine/connect?id=${id}`}><Icon name="connections" />Connection</Link></>}</>}>
      <div className="stack">
        <Recorder strip={strip} api={`/api/machine/${id}/series?days=${d.days}`} units={units} kinds={kinds(d.names, cfg)} latest={d.latest} focus={focus} want={want} first={first} fresh={m.checked} old={m.status === "silent"} />
        {d.can_edit && d.hints.map((h: Json) => <Suggestion key={h.sensor + h.state + h.side} h={h} base={base} count />)}
        <div><Tabs label="About this machine" tabs={tabs} now={on} go={go} />
          <div role="tabpanel">
            {on === "events" && <div className="master"><EventLog key={kind ?? ""} machine={m.id} sensors={d.names} units={units} picked={event?.key} pick={setEvent} start={kind ? { kind } : undefined} high="440px" /><Inspector e={event} units={units} show={show} /></div>}
            {on === "now" && <div className="panel flush"><div className="split-2"><Scheme shape={shapeOf(m)} pins={rows} bad={bad} now={want?.s} pick={(n) => setWant({ s: n })} run={["loaded", "running"].includes(state) && s.tone === "on"} label={`Flow diagram of ${m.name}`} /><Values rows={rows} now={want?.s} pick={(n) => setWant({ s: n })} /></div></div>}
            {on === "trust" && <section className="panel"><Trust health={d.health} units={units} period="the last day" /></section>}
            {on === "limits" && <section className="panel"><Limits sensors={d.r.sensors} states={d.states} limited={d.limited} cfg={cfg} base={base} none={d.no_limits} changes={d.changes} share={strip.share} learned={`Learned from ${stampYear(wall(m.normal_from))} to ${stampYear(wall(m.normal_to))}.`} /></section>}
          </div></div>
        {d.can_edit && d.siblings.length > 0 && <section className="panel side-by"><div><h2>Give other machines the same setup</h2><p className="hint">{d.siblings.slice(0, 6).join(", ")}{d.siblings.length > 6 && ` and ${d.siblings.length - 6} more`} {d.siblings.length === 1 ? "is" : "are"} of the same type. Each one keeps the limits it learned itself.</p></div>
          <Act to={`${base}/copy`} ask={[`Replace the setup of ${many(d.siblings.length, "other machine")} of this type?`, "Copy the setup"]} done="Setup copied."><Icon name="copy" />Copy this setup</Act></section>}
        {d.is_manager && <p><Remove m={m} /></p>}
      </div>
    </Page>
  );
}
