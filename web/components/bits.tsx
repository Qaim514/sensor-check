"use client";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { type FormEvent, type ReactNode, createContext, useCallback, useContext, useEffect, useId, useRef, useState } from "react";
import { type Answer, type Failure, type Json, send } from "@/lib/api";
import { ago, now } from "@/lib/format";
import { Icon } from "./icons";

/* ---------------------------------------------------------------- what every page knows */

export const ShellData = createContext<Json>(null);
export const useShell = () => useContext(ShellData);
export const useId_ = () => useSearchParams().get("id");

/* ---------------------------------------------------------------- short messages after an action */

export function tell(text: string, bad = false) {
  dispatchEvent(new CustomEvent("tell", { detail: { text, bad } }));
}

export function Toasts() {
  const [list, setList] = useState<{ id: number; text: string; bad: boolean }[]>([]);
  useEffect(() => {
    let n = 0;
    const add = (e: Event) => {
      const id = ++n, d = (e as CustomEvent).detail;
      setList((l) => [...l.slice(-2), { id, ...d }]);
      setTimeout(() => setList((l) => l.filter((x) => x.id !== id)), d.bad ? 9000 : 4000);
    };
    addEventListener("tell", add);
    return () => removeEventListener("tell", add);
  }, []);
  return <div className="toasts" role="status" aria-live="polite">{list.map((t) => <p key={t.id} className={t.bad ? "toast bad" : "toast"}>{t.text}</p>)}</div>;
}

/* ---------------------------------------------------------------- one question before something is removed */

export const sure = (text: string, yes: string) => new Promise<boolean>((done) => dispatchEvent(new CustomEvent("sure", { detail: { text, yes, done } })));

export function Sure() {
  const box = useRef<HTMLDialogElement>(null);
  const [q, setQ] = useState<{ text: string; yes: string; done: (b: boolean) => void } | null>(null);
  useEffect(() => { const f = (e: Event) => setQ((e as CustomEvent).detail); addEventListener("sure", f); return () => removeEventListener("sure", f); }, []);
  useEffect(() => { if (q) box.current?.showModal(); else box.current?.close(); }, [q]);
  const say = (b: boolean) => { q?.done(b); setQ(null); };
  return (
    <dialog ref={box} aria-labelledby="sure-text" onCancel={(e) => { e.preventDefault(); say(false); }}>
      {q && <div className="dialog"><h2 id="sure-text">{q.text}</h2><div className="end"><button type="button" className="button danger" onClick={() => say(true)}>{q.yes}</button><button type="button" className="button" autoFocus onClick={() => say(false)}>Keep it as it is</button></div></div>}
    </dialog>
  );
}

/* ---------------------------------------------------------------- forms */

type FormProps = {
  to: string; done?: string; children: ReactNode; className?: string; stay?: boolean;
  after?: (a: Answer) => void; values?: (f: FormData) => FormData | Record<string, string>;
};

/** A form that says what went wrong next to its button and never loses what a person typed. */
export function Form({ to, done, children, className, stay, after, values }: FormProps) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<Failure | null>(null);
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (busy) return;
    const by = (e.nativeEvent as SubmitEvent).submitter as HTMLButtonElement | null;
    const form = e.currentTarget, data = new FormData(form, by ?? undefined);
    setBusy(true);
    setError(null);
    const a = await send(to, values ? values(data) : data);
    setBusy(false);
    if (!a.ok) return setError(a.error);
    if (done) tell(done);
    after?.(a);
    if (!stay && !after && a.go) router.push(a.go);
  }
  return (
    <form className={className} onSubmit={submit} aria-busy={busy}>
      <fieldset disabled={busy} className="bare">{children}</fieldset>
      {error && <p className="problem" role="alert">{error.text}</p>}
    </form>
  );
}

export function Field({ label, hint, children, unit }: { label: string; hint?: ReactNode; children: ReactNode; unit?: string }) {
  return (
    <label className="field"><span className="label">{label}</span>
      <span className={unit ? "with-unit" : undefined}>{children}{unit && <i>{unit}</i>}</span>
      {hint && <small>{hint}</small>}
    </label>
  );
}

/** A button that does one thing at once. */
export function Act({ to, values, done, ask, className = "button", children, after, gone }: {
  to: string; gone?: string; values?: Record<string, string>; done?: string; ask?: [question: string, yes: string]; className?: string; children: ReactNode; after?: (a: Answer) => void;
}) {
  const [busy, setBusy] = useState(false);
  return (
    <button type="button" className={className} disabled={busy} onClick={async () => {
      if (ask && !(await sure(...ask))) return;
      setBusy(true);
      const a = await send(to, values, gone);
      setBusy(false);
      if (!a.ok) return tell(a.error!.text, true);
      if (done) tell(done);
      if (after) after(a);
    }}>{children}</button>
  );
}

export function Dialog({ title, button, className = "button", children }: { title: string; button: ReactNode; className?: string; children: (close: () => void) => ReactNode }) {
  const box = useRef<HTMLDialogElement>(null);
  const [open, setOpen] = useState(false);
  const id = useId();
  useEffect(() => { if (open) box.current?.showModal(); else box.current?.close(); }, [open]);
  const close = useCallback(() => setOpen(false), []);
  return (
    <>
      <button type="button" className={className} onClick={() => setOpen(true)}>{button}</button>
      <dialog ref={box} aria-labelledby={id} onClose={close} onClick={(e) => e.target === box.current && close()}>
        {open && <div className="dialog"><header><h2 id={id}>{title}</h2><button type="button" className="quiet square" aria-label="Close" onClick={close}><Icon name="close" /></button></header>{children(close)}</div>}
      </dialog>
    </>
  );
}

/* ---------------------------------------------------------------- page parts */

export function Page({ title, over, lead, acts, children }: { title: ReactNode; over?: ReactNode; lead?: ReactNode; acts?: ReactNode; children?: ReactNode }) {
  useEffect(() => { if (typeof title === "string") document.title = `${title} | Sensor Check`; }, [title]);
  return (
    <>
      <header className="head"><div>{over && <p className="over">{over}</p>}<h1>{title}</h1>{lead && <p className="lead">{lead}</p>}</div>{acts && <div className="acts noprint">{acts}</div>}</header>
      {children}
    </>
  );
}

export function Panel({ title, side, hint, children, className = "", id, flush }: { title?: ReactNode; side?: ReactNode; hint?: ReactNode; children: ReactNode; className?: string; id?: string; flush?: boolean }) {
  return (
    <section className={`panel ${flush ? "flush" : ""} ${className}`} id={id}>
      {(title || side) && <header><h2>{title}</h2>{side}</header>}
      {hint && <p className="hint">{hint}</p>}
      {children}
    </section>
  );
}

export function Trouble({ error }: { error: Failure }) {
  return <Page title={error.title} lead={error.text}><p><Link className="button" href="/">Go to the overview</Link></p></Page>;
}

export function Loading() {
  return <div className="loading" role="status"><span className="pen" aria-hidden="true" /><span className="sr">Loading</span></div>;
}

export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return <div className="empty"><h3>{title}</h3>{children}</div>;
}

export type Tab = { key: string; name: string; count?: number; tone?: string };

export function useHash(first: string) {
  const [hash, setHash] = useState(first);
  useEffect(() => {
    const read = () => setHash(location.hash.slice(1) || first);
    read();
    addEventListener("hashchange", read);
    return () => removeEventListener("hashchange", read);
  }, [first]);
  const go = useCallback((h: string) => { history.replaceState(null, "", `${location.pathname}${location.search}#${h}`); setHash(h); }, []);
  return [hash, go] as const;
}

export function Tabs({ tabs, now, go, label }: { tabs: Tab[]; now: string; go: (k: string) => void; label: string }) {
  return (
    <div className="tabs" role="tablist" aria-label={label} onKeyDown={(e) => {
      const i = tabs.findIndex((t) => t.key === now), step = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
      if (!step) return;
      const next = tabs[(i + step + tabs.length) % tabs.length];
      go(next.key);
      (e.currentTarget.querySelector(`[data-key="${next.key}"]`) as HTMLElement)?.focus();
    }}>
      {tabs.map((t) => (
        <button key={t.key} data-key={t.key} type="button" role="tab" aria-selected={t.key === now} tabIndex={t.key === now ? 0 : -1} onClick={() => go(t.key)}>
          {t.name}{t.count !== undefined && <b className={t.count ? t.tone : undefined}>{t.count.toLocaleString("en")}</b>}
        </button>
      ))}
    </div>
  );
}

export function Links({ items, label }: { items: [string, string, boolean][]; label: string }) {
  return <nav className="switch" aria-label={label}>{items.map(([href, name, on]) => <Link key={href} href={href} scroll={false} aria-current={on ? "page" : undefined}>{name}</Link>)}</nav>;
}

export function Copy({ text, label = "Copy" }: { text: string; label?: string }) {
  return <button type="button" className="button small" onClick={async () => { try { await navigator.clipboard.writeText(text); tell("Copied."); } catch { tell("Select the text and copy it yourself. The browser did not allow it.", true); } }}><Icon name="copy" />{label}</button>;
}

/* ---------------------------------------------------------------- machine status */

export function status(st: string | null): { tone: string; name: string } {
  const s = st || "waiting";
  if (s.startsWith("error")) return { tone: "alarm", name: "Checks stopped" };
  if (s === "silent") return { tone: "alarm", name: "No readings" };
  if (s === "late") return { tone: "warn", name: "Wrong or late time" };
  if (s === "learning") return { tone: "learn", name: "Learning" };
  if (s === "running") return { tone: "on", name: "Watching" };
  if (s === "starting") return { tone: "learn", name: "Starting" };
  return { tone: "none", name: "Waiting for readings" };
}

export function Lamp({ st }: { st: string | null }) {
  const s = status(st);
  return <span className={`lamp ${s.tone}`}><i aria-hidden="true" />{s.name}</span>;
}

/** The age of a reading, counted on screen, so a person sees that the page is alive. */
export function Since({ t }: { t: number | null | undefined }) {
  const [, tick] = useState(0);
  useEffect(() => { const i = setInterval(() => tick((n) => n + 1), 1000); return () => clearInterval(i); }, []);
  if (!t) return <>never</>;
  const s = Math.max(0, Math.round((now() - t) / 1000));
  return <>{s < 90 ? `${s} s ago` : ago(t)}</>;
}
