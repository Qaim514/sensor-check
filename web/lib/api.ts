"use client";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";

// The shape of each page comes from the Python app, see render() in app/common.py
// eslint-disable-next-line @typescript-eslint/no-explicit-any
export type Json = any;

/** The Python app speaks in its own addresses. This turns them into pages of the interface. */
export function route(to: string): string {
  const [rest, hash] = to.split("#");
  const [path, query] = rest.split("?");
  const more = (query ? `&${query}` : "") + (hash ? `#${hash}` : "");
  const m = path.match(/^\/(alarm|ticket|machine|run)\/([\w-]+)(?:\/(setup|connect))?$/);
  if (!m) return to;
  return `/${m[1] === "run" ? "report" : m[1]}${m[3] ? `/${m[3]}` : ""}?id=${m[2]}${more}`;
}

export type Failure = { title: string; text: string; status: number };

function failure(j: Json, status: number): Failure {
  return { title: j?.title ?? (j?.problem ? "This was not saved" : "This did not work"), text: j?.problem ?? j?.text ?? j?.error ?? "Try it again.", status };
}

const OFFLINE: Failure = { title: "No connection to Sensor Check", text: "Check that the app is still running. This page tries again by itself.", status: 0 };

async function read(r: Response): Promise<Json> {
  try { return await r.json(); } catch { return { title: "This did not work", text: `The app answered with error ${r.status}.` }; }
}

/** The data of a page. Old data stays on screen while new data is on its way. */
export function useData(path: string | null, every = 0, once = false) {
  const router = useRouter();
  const [data, setData] = useState<Json>(null);
  const [error, setError] = useState<Failure | null>(null);
  const asked = useRef(0);
  const load = useCallback(async () => {
    if (!path) return;
    const id = ++asked.current;
    try {
      const r = await fetch(`/api/app${path}`, { headers: { Accept: "application/json" } });
      const j = await read(r);
      if (id !== asked.current) return;
      if (j.go) return router.replace(route(j.go));
      if (!r.ok) return setError(failure(j, r.status));
      setData(j);
      setError(null);
    } catch {
      if (id === asked.current) setError(OFFLINE);
    }
  }, [path, router]);
  useEffect(() => { setData(null); setError(null); }, [path]);
  useEffect(() => {
    load();
    const again = (e?: Event) => { const gone = (e as CustomEvent | undefined)?.detail; if (!document.hidden && !(gone && path?.startsWith(gone))) load(); };
    if (!once) addEventListener("changed", again);
    const t = every ? setInterval(() => again(), every) : undefined;
    return () => { removeEventListener("changed", again); clearInterval(t); asked.current++; };
  }, [load, every, once, path]);
  return { data, error, reload: load };
}

export type Answer = { ok: boolean; go: string | null; data: Json; error: Failure | null };

/** Send a form. Every page on screen then asks for its data again, except the page of a thing that is `gone`. */
export async function send(path: string, values: FormData | Record<string, string | number | null | undefined> = {}, gone?: string): Promise<Answer> {
  let body: FormData | URLSearchParams;
  if (values instanceof FormData) body = values;
  else {
    body = new URLSearchParams();
    for (const [k, v] of Object.entries(values)) if (v !== null && v !== undefined) body.set(k, String(v));
  }
  try {
    const r = await fetch(`/api/app${path}`, { method: "POST", body, headers: { Accept: "application/json" } });
    const j = await read(r);
    if (!r.ok) return { ok: false, go: null, data: j, error: failure(j, r.status) };
    dispatchEvent(new CustomEvent("changed", { detail: gone }));
    return { ok: true, go: j.go ? route(j.go) : null, data: j, error: null };
  } catch {
    return { ok: false, go: null, data: null, error: OFFLINE };
  }
}

/** The same for a big file, with the share that is already sent. */
export function upload(path: string, file: File, progress: (share: number) => void): Promise<Answer> {
  return new Promise((done) => {
    const x = new XMLHttpRequest(), form = new FormData();
    form.set("file", file);
    x.open("POST", `/api/app${path}`);
    x.setRequestHeader("Accept", "application/json");
    x.upload.onprogress = (e) => e.lengthComputable && progress(e.loaded / e.total);
    x.onerror = () => done({ ok: false, go: null, data: null, error: OFFLINE });
    x.onload = () => {
      let j: Json = null;
      try { j = JSON.parse(x.responseText); } catch { /* shown as a failure below */ }
      const ok = x.status < 400 && !!j;
      done({ ok, go: ok && j.go ? route(j.go) : null, data: j, error: ok ? null : failure(j, x.status) });
    };
    x.send(form);
  });
}
