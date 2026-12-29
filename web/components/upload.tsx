"use client";
import { useRouter } from "next/navigation";
import { type ReactNode, useState } from "react";
import { type Failure, send, upload } from "@/lib/api";
import { tell } from "./bits";
import { Icon } from "./icons";

export function Upload({ max, title = "Drop a CSV file here, or select one" }: { max: number; title?: string }) {
  const router = useRouter();
  const [over, setOver] = useState(false), [share, setShare] = useState<number | null>(null), [error, setError] = useState<Failure | null>(null);
  async function take(file?: File) {
    if (!file || share !== null) return;
    if (file.size > max * 1_048_576) return setError({ title: "", text: `This file is larger than ${max} MB. Export a shorter period or fewer sensors.`, status: 400 });
    setError(null); setShare(0);
    const a = await upload("/upload", file, setShare);
    setShare(null);
    if (a.ok && a.go) router.push(a.go); else setError(a.error);
  }
  return (
    <div>
      <label className={`drop ${over ? "over-it" : ""}`} onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)} onDrop={(e) => { e.preventDefault(); setOver(false); take(e.dataTransfer.files[0]); }}>
        <Icon name="file" size={24} /><b>{share === null ? title : share < 1 ? "Sending the file" : "Reading the file"}</b>
        <small>{share === null ? `One row for each time, one column for each sensor, up to ${max} MB. The file stays on this computer.` : share < 1 ? `${Math.round(share * 100)}%` : "A large file can take a minute."}</small>
        {share !== null && <span className="fill"><i style={{ width: `${share * 100}%` }} /></span>}
        <input type="file" name="file" accept=".csv,.txt,.tsv,text/csv" disabled={share !== null} onChange={(e) => { take(e.target.files?.[0]); e.target.value = ""; }} />
      </label>
      {error && <p className="problem" role="alert" style={{ margin: "10px 0 0" }}>{error.text}</p>}
    </div>
  );
}

export function Sample({ className, children }: { className: string; children: ReactNode }) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  return <button type="button" className={className} disabled={busy} onClick={async () => { setBusy(true); const a = await send("/sample"); setBusy(false); if (a.ok && a.go) router.push(a.go); else tell(a.error!.text, true); }}>
    {className === "way" ? <><Icon name="try" size={24} /><span>{busy ? <><b>Checking the sample</b><small>This takes a few seconds.</small></> : children}</span></> : busy ? "Checking the sample" : children}</button>;
}
