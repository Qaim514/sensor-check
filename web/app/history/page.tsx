"use client";
import { useEffect, useRef, useState } from "react";
import { Page, Panel } from "@/components/bits";
import { type Col, Grid } from "@/components/grid";
import type { Json } from "@/lib/api";
import { clock, day, wall } from "@/lib/format";

const COLS: Col<Json>[] = [
  { key: "at", name: "Time", w: "118px", cell: (x) => <span>{day(wall(x.at))} <b>{clock(wall(x.at))}</b></span> }, { key: "who", name: "Person", w: "minmax(110px, 170px)", cell: (x) => x.who },
  { key: "action", name: "Change", w: "minmax(150px, 230px)", cell: (x) => x.action }, { key: "object", name: "Where", w: "minmax(120px, 240px)", from: 620, cell: (x) => <span title={x.object}>{x.object}</span> }, { key: "detail", name: "Detail", w: "minmax(160px, 1fr)", from: 820, cell: (x) => <span title={x.detail}>{x.detail}</span> },
];

export default function History() {
  const [q, setQ] = useState(""), [who, setWho] = useState(""), [got, setGot] = useState<{ rows: Json[]; count: number; names: string[]; end: boolean; error: string }>({ rows: [], count: 0, names: [], end: false, error: "" }), [busy, setBusy] = useState(true), run = useRef(0);
  async function ask(before?: number) {
    const id = ++run.current;
    setBusy(true);
    try {
      const r = await fetch(`/api/app/history?${new URLSearchParams({ q, who, ...(before ? { before: String(before) } : {}) })}`), j = await r.json();
      if (id !== run.current) return;
      if (!r.ok || !j.items) throw new Error(j.text);
      setGot((g) => ({ rows: before ? [...g.rows, ...j.items] : j.items, count: j.count ?? g.count, names: j.names, end: j.items.length < 200, error: "" }));
    } catch (e) { if (id === run.current) setGot((g) => ({ ...g, end: true, error: (e as Error).message || "The history could not be loaded. Check that the app is still running." })); }
    if (id === run.current) setBusy(false);
  }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { const t = setTimeout(() => ask(), 200); return () => clearTimeout(t); }, [q, who]);
  return (
    <Page title="History" lead="Who changed what: every setup, limit, answer and account change, with a name.">
      <Panel flush className="log"><div className="bar"><input type="search" className="grow" placeholder="Person, machine or change" aria-label="Search the history" value={q} onChange={(e) => setQ(e.target.value)} />
        {got.names.length > 1 && <select aria-label="Person" value={who} onChange={(e) => setWho(e.target.value)}><option value="">Everyone</option>{got.names.map((n) => <option key={n}>{n}</option>)}</select>}</div>
        {got.error && <p className="problem" role="alert">{got.error}</p>}
        <Grid label="Who changed what" rows={got.rows} cols={COLS} id={(x) => String(x.id)} busy={busy} more={got.end || !got.rows.length ? null : () => ask(got.rows[got.rows.length - 1].id)} high="calc(100vh - 240px)" empty={<><b>{q || who ? "Nothing matches" : "Nothing was changed yet"}</b><p>{q || who ? "Try a shorter word." : "Changes appear here."}</p></>} />
        <p className="g-foot">{got.rows.length.toLocaleString("en")} of {got.count.toLocaleString("en")} shown</p></Panel>
    </Page>
  );
}
