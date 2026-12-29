"use client";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Empty, Loading, Page, Panel, Trouble } from "@/components/bits";
import { Icon } from "@/components/icons";
import { type Json, useData } from "@/lib/api";
import { num, whole } from "@/lib/format";

export default function Savings() {
  const month = useSearchParams().get("month") ?? "", { data, error } = useData(`/savings?month=${encodeURIComponent(month)}`);
  if (!data) return error ? <Trouble error={error} /> : <Loading />;
  const { rep } = data, cur = rep.site.currency, t = rep.total;
  const money = (v: number | null) => (v === null || v === undefined ? null : `${whole(v)} ${cur}`.trim()), kwh = (v: number | null) => (v === null || v === undefined ? null : `${whole(v)} kWh`);
  const top = Math.max(1, ...rep.rows.flatMap((x: Json) => [x.night_kwh ?? 0, x.leak_kwh ?? 0])), unpriced = rep.site.price_kwh === null || rep.site.stop_cost === null;
  const Bar = ({ v, m }: { v: number | null; m: string | null }) => v === null || v === undefined ? <span className="hint">not known</span> : <>{kwh(v)}{m && <small>{m}</small>}{v > 0 && <span className="inbar" style={{ width: `${(100 * v) / top}%` }} aria-hidden="true" />}</>;
  return (
    <Page title={`Savings, ${rep.name}`} lead={rep.whole ? undefined : "This month is not over, so the numbers still grow."}
      acts={<><nav className="switch" aria-label="Month"><Link href={`/savings?month=${data.before}`}>Month before</Link>{rep.whole && <Link href={`/savings?month=${data.after}`}>Month after</Link>}</nav><button type="button" className="button" onClick={() => print()}><Icon name="print" />Print or save as PDF</button><a className="button" href={`/api/app/savings.csv?month=${data.month}`} download><Icon name="download" />Download as CSV</a></>}>
      <div className="stack">
        {unpriced && <p className="notice">Money needs prices. {data.is_manager ? <><Link href="/settings">Enter the price of energy and the cost of a stop</Link>.</> : "Ask a manager to enter them."}</p>}
        {rep.rows.length ? <>
          <dl className="money">{([["Lost to air leaks", t.leak_cost, kwh(t.leak_kwh), "What the leaks wasted"], ["Used outside working hours", t.night_cost, kwh(t.night_kwh), "Some of it may be needed"], ["Stops avoided", t.stop_value, `${num(t.stop_hours ?? 0)} hours`, "Entered on finished tickets"]] as [string, number | null, string | null, string][]).map(([name, v, amount, note]) =>
            <div key={name}><dt>{name}</dt><dd className={v === null && !amount ? "none" : ""}>{money(v) ?? amount ?? "Not known yet"}</dd><dd className="sub">{v !== null && amount ? `${amount}. ` : ""}{note}</dd></div>)}</dl>
          <Panel title="Machine by machine"><div className="scroll"><table><thead><tr><th>Machine</th><th className="n">Days with readings</th><th className="n">Energy</th><th>Outside working hours</th><th>Air leaks</th><th>Stops avoided</th></tr></thead>
            <tbody>{rep.rows.map((x: Json) => <tr key={x.id}><td><Link href={`/machine?id=${x.id}&days=30`}><b>{x.machine}</b></Link>{x.why.length > 0 && <small>{x.why.join(", ")}</small>}</td><td className="n">{num(x.days)}</td><td className="n">{kwh(x.kwh) ?? <span className="hint">not known</span>}</td>
              <td className="v inbar-box"><Bar v={x.night_kwh} m={money(x.night_cost)} /></td><td className="v inbar-box"><Bar v={x.leak_kwh} m={money(x.leak_cost)} /></td><td>{x.stop_hours ? `${num(x.stop_hours)} hours` : "None"}{x.stops.map((s: Json) => <small key={s.id}><Link href={`/ticket?id=${s.id}`}>{s.title}</Link></small>)}</td></tr>)}</tbody></table></div></Panel>
        </> : <Empty title="There are no readings from this month"><p>Choose another month, or connect a machine.</p></Empty>}
        <Panel title="How this is counted"><dl className="terms"><dt>Air leaks</dt><dd>The extra time a machine was loaded during alarms about loaded time, compared with its normal share, times the extra power. Alarms marked false are left out. Other causes of a high load are counted too.</dd><dt>Outside working hours</dt><dd>All energy on the meter outside the working hours in the settings. Some of it may be needed.</dd><dt>Stops avoided</dt><dd>Only the hours that a person entered on a finished ticket.</dd></dl></Panel>
      </div>
    </Page>
  );
}
