"use client";
import Link from "next/link";
import { useState } from "react";
import { Act, Copy, Loading, Page, Panel, Trouble, useId_ } from "@/components/bits";
import { useData } from "@/lib/api";
import { ago } from "@/lib/format";

export default function Connect() {
  const id = useId_(), { data, error } = useData(id ? `/machine/${id}/connect` : null, 10_000), [key, setKey] = useState<string | null>(null);
  if (!data) return error || !id ? <Trouble error={error ?? { title: "Choose a machine", text: "The address of this page has no machine in it.", status: 404 }} /> : <Loading />;
  const { m, url, sensors } = data;
  const curl = `curl ${url}/api/ingest -H "Authorization: Bearer ${key ?? "YOUR_KEY"}" -H "Content-Type: application/json" \\\n  -d '${JSON.stringify({ machine: m.name, readings: [{ sensor: sensors[0] ?? "pressure_bar", t: "2026-12-28T10:00:00Z", value: 7.4 }] }).replaceAll("'", "'\\''")}'`;
  return (
    <Page title={`Connect ${m.name}`} over={<Link href={`/machine?id=${id}`}>Back to {m.name}</Link>} lead="The gateway runs near the machine. It reads MQTT, Modbus or CSV files, keeps readings on site when the connection drops, and sends them later." acts={<Link className="button" href={`/machine?id=${id}`}>Go to the machine</Link>}>
      <div className="stack">
        <p className={m.last_live ? "live-line on" : "live-line"} role="status"><i aria-hidden="true" />{m.last_live ? `Readings are arriving. The last ones came ${ago(m.last_live)}.` : "Waiting for the first readings. This line changes by itself when they arrive."}</p>
        {key ? <div className="key-box" role="status"><b>The key for this machine. Copy it now, because it is not shown again.</b><code className="key-text">{key}</code><Copy text={key} label="Copy the key" /></div>
          : <Panel title="1. Make a key" hint="The gateway shows it with every message, so nobody else can add readings."><Act to={`/machine/${id}/connect`} className="button main" after={(a) => setKey(a.data.key)}>Make a key for this machine</Act></Panel>}
        <div className="half"><Panel title="2. Set up the gateway"><ol className="steps"><li>Copy <code>gateway.example.json</code> to <code>gateway.json</code> on the computer near the machine.</li><li>Set <code>server</code> to <code>{url}</code> and <code>machine</code> to <code>{m.name}</code>. Put the key in the variable <code>SENSOR_CHECK_KEY</code>.</li>
          <li>Fill in the MQTT topics or Modbus registers{sensors.length ? <>, and use these sensor names: {sensors.map((s: string, i: number) => <span key={s}>{i > 0 && ", "}<code>{s}</code></span>)}</> : ""}.</li><li>Run <code>python gateway.py gateway.json</code>.</li></ol></Panel>
          <Panel title="Or send them yourself" side={<Copy text={curl} />} hint="Node-RED, a PLC gateway or a script can send the same request. Use a time in UTC, and a reading for every sensor at every interval, even when it did not change."><pre>{curl}</pre></Panel></div>
      </div>
    </Page>
  );
}
