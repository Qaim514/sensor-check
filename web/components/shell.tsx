"use client";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { type ReactNode, useEffect, useMemo, useRef, useState } from "react";
import { type Json, send, useData } from "@/lib/api";
import { clock, day, many, now, num, setClock, stateName, wall } from "@/lib/format";
import { Loading, ShellData, Sure, Toasts, Trouble, status, tell } from "./bits";
import { Icon } from "./icons";
import { wrong } from "./parts";
import { Symbol } from "./scheme";

type Item = { href: string; name: string; icon: string; phase: number; group: number; role?: "edit" | "manage" };
const ITEMS: Item[] = [
  { href: "/", name: "Overview", icon: "overview", phase: 1, group: 0 },
  { href: "/alarms", name: "Alarms", icon: "alarms", phase: 2, group: 0 },
  { href: "/tickets", name: "Repairs", icon: "tickets", phase: 4, group: 0 },
  { href: "/savings", name: "Savings", icon: "savings", phase: 4, group: 0 },
  { href: "/history", name: "History", icon: "history", phase: 2, group: 0, role: "edit" },
  { href: "/connections", name: "Connections", icon: "connections", phase: 4, group: 1, role: "manage" },
  { href: "/people", name: "People", icon: "people", phase: 2, group: 1, role: "manage" },
  { href: "/settings", name: "Settings", icon: "settings", phase: 2, group: 1, role: "manage" },
];
const BARE = ["/login", "/first"];

/** A trace that leaves its band: what the app looks for. */
export function Mark({ size = 24 }: { size?: number }) {
  return <svg className="mark" width={size} height={size} viewBox="0 0 24 24" aria-hidden="true"><rect width="24" height="24" rx="2" fill="var(--acc-fill)" /><path d="M3 8.5h18M3 17.5h18" stroke="#fff" strokeOpacity=".45" strokeWidth="1" /><path d="M3 13h5l2 2 3.5-10L16 15l1.5-2H21" fill="none" stroke="#fff" strokeWidth="1.8" strokeLinejoin="round" /></svg>;
}

export function Shell({ children }: { children: ReactNode }) {
  const path = usePathname();
  return <>{BARE.includes(path) ? <main className="gate">{children}</main> : <Inside path={path}>{children}</Inside>}<Toasts /><Sure /></>;
}

function Inside({ path, children }: { path: string; children: ReactNode }) {
  const { data, error } = useData("/shell", 10_000), id = useSearchParams().get("id"), [open, setOpen] = useState(false);
  useEffect(() => setOpen(false), [path, id]);
  if (data) setClock(data.tz, data.now);
  const items = useMemo(() => ITEMS.filter((i) => data && data.phase >= i.phase && (!i.role || (i.role === "edit" ? data.can_edit : data.is_manager))), [data]);
  if (!data) return <main className="gate">{error ? <Trouble error={error} /> : <Loading />}</main>;
  const alarms = data.machines.reduce((n: number, m: Json) => n + m.alarms, 0), one = /^\/machine(\/|$)/.test(path) && data.machines.length > 0;
  const on = (href: string) => (href === "/" ? path === "/" || path.startsWith("/report") || path.startsWith("/machine") : path === href || path === href.replace(/s$/, ""));
  const link = (i: Item) => (
    <Link key={i.href} href={i.href} aria-current={on(i.href) ? "page" : undefined}>
      <Icon name={i.icon} size={20} /><span>{i.name}</span>{i.href === "/alarms" && alarms > 0 && <b aria-label={`${alarms} open`}>{alarms > 99 ? "99+" : alarms}</b>}
    </Link>
  );
  return (
    <ShellData.Provider value={data}>
      <a className="skip" href="#main">Skip to the page</a>
      <header className="top">
        <Link className="brand" href="/"><Mark /><span>Sensor Check</span></Link>
        <Find items={items} machines={data.machines} />
        {data.phase >= 2 && data.machines.length > 0 && <Link className={alarms ? "top-alarm on" : "top-alarm"} href="/alarms"><Icon name={alarms ? "alarm" : "check"} />{alarms ? many(alarms, "open alarm") : "No open alarms"}</Link>}
        <Clock tz={data.tz} />
        <Shift /><Me user={data.user} />
      </header>
      <nav className={open ? "rail open" : "rail"} id="menu" aria-label="Main">
        <div>{items.filter((i) => !i.group).map(link)}</div><div>{items.filter((i) => i.group).map(link)}</div>
      </nav>
      <nav className="dock" aria-label="Quick pages">{items.slice(0, 3).map(link)}<button type="button" aria-expanded={open} aria-controls="menu" onClick={() => setOpen((o) => !o)}><Icon name={open ? "close" : "menu"} size={20} /><span>Menu</span></button></nav>
      <div className={one ? "work with-pane" : "work"}>
        {one && <Assets machines={data.machines} id={id} edit={data.can_edit} />}
        <main id="main" tabIndex={-1}>
          {error && <p className="offline" role="alert">{error.title}. {error.text}</p>}
          {children}
          <p className="foot">Sensor Check does not replace the safety alarms on a machine.</p>
        </main>
      </div>
    </ShellData.Provider>
  );
}

/** All machines beside the one that is open, with their value of this moment. */
function Assets({ machines, id, edit }: { machines: Json[]; id: string | null; edit: boolean }) {
  const [text, setText] = useState(""), list = useRef<HTMLUListElement>(null), q = text.trim().toLowerCase();
  const sorted = useMemo(() => [...machines].sort((a, b) => a.name.localeCompare(b.name, "en", { numeric: true })), [machines]), rows = sorted.filter((m) => !q || `${m.name} ${m.type}`.toLowerCase().includes(q));
  useEffect(() => { list.current?.querySelector("[aria-current]")?.scrollIntoView({ block: "nearest" }); }, [id]);
  return (
    <nav className="assets" aria-label="Machines">
      <header><h2>Machines</h2>{edit && <Link className="square" href="/machines/new" title="Add a machine" aria-label="Add a machine"><Icon name="plus" /></Link>}</header>
      {machines.length > 8 && <input type="search" placeholder="Filter" aria-label="Filter the machines" value={text} onChange={(e) => setText(e.target.value)} />}
      <ul ref={list}>{rows.slice(0, 300).map((m) => { const s = says(m); return (
        <li key={m.id}><Link className="asset" href={`/machine?id=${m.id}`} aria-current={id === String(m.id) ? "page" : undefined}><Symbol m={m} tone={s.tone} /><b>{m.name}</b><span className="v">{m.reading ? `${num(m.reading.value)} ${m.reading.unit}` : ""}</span><small className={s.tone}>{s.text}</small></Link></li>); })}
        {!rows.length && <li className="hint pad">No machine has this name.</li>}</ul>
    </nav>
  );
}

/** The state of a machine in a few words. */
export function says(m: Json): { text: string; tone: string } {
  const s = status(m.status);
  if (s.tone === "alarm") return { text: s.name, tone: "alarm" };
  if (m.alarms) return { text: m.newest ? wrong(m.newest) : many(m.alarms, "open alarm"), tone: "alarm" };
  if (s.tone !== "on") return { text: s.name, tone: s.tone };
  const state = m.state ?? m.summary?.state;
  return { text: state && state !== "unknown" ? stateName(state) : s.name, tone: "on" };
}

function Clock({ tz }: { tz: string }) {
  const [t, setT] = useState(0);
  useEffect(() => { const f = () => setT(wall(now())); f(); const i = setInterval(f, 1000); return () => clearInterval(i); }, [tz]);
  return <span className="time" title={`Time at the site, ${tz}`}>{t ? <><span>{day(t)}</span><b>{clock(t, true)}</b></> : ""}</span>;
}

function Shift() {
  const [shift, setShift] = useState("day");
  useEffect(() => setShift(document.documentElement.dataset.shift ?? "day"), []);
  const other = shift === "day" ? "night" : "day";
  return (
    <button type="button" className="square" title={other === "night" ? "Dark colours" : "Light colours"} aria-label={`Use ${other} colours`} onClick={() => {
      document.documentElement.dataset.shift = other;
      try { localStorage.setItem("shift", other); } catch { /* private window: only for now */ }
      setShift(other);
      dispatchEvent(new Event("shift"));
    }}><Icon name={other} /></button>
  );
}

function Me({ user }: { user: Json }) {
  const router = useRouter();
  if (!user?.id) return null;
  return (
    <><Link className="me" href="/me" title={`Your account, ${user.email}`}><i aria-hidden="true">{user.name.trim().charAt(0).toUpperCase()}</i><span>{user.name}</span></Link>
      <button type="button" className="square" title="Log out" aria-label="Log out" onClick={async () => { const a = await send("/logout"); if (a.ok) router.push("/login"); else tell(a.error!.text, true); }}><Icon name="out" /></button></>
  );
}

/** Jump to any page or machine. Opens with Ctrl K, or with a slash. */
function Find({ items, machines }: { items: Item[]; machines: Json[] }) {
  const router = useRouter();
  const box = useRef<HTMLDialogElement>(null);
  const [text, setText] = useState("");
  const [at, setAt] = useState(0);
  const all = useMemo(() => [
    ...machines.map((m) => ({ href: `/machine?id=${m.id}`, name: m.name, note: m.alarms ? `${m.alarms} open` : status(m.status).name })),
    ...items.map((i) => ({ href: i.href, name: i.name, note: "Page" })),
  ], [items, machines]);
  const hits = all.filter((x) => x.name.toLowerCase().includes(text.trim().toLowerCase())).slice(0, 12);
  const open = () => { setText(""); setAt(0); box.current?.showModal(); };
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      const typing = /^(INPUT|TEXTAREA|SELECT)$/.test((e.target as HTMLElement).tagName);
      if ((e.key === "k" && (e.ctrlKey || e.metaKey)) || (e.key === "/" && !typing)) { e.preventDefault(); open(); }
    };
    addEventListener("keydown", key);
    return () => removeEventListener("keydown", key);
  }, []);
  const go = (href?: string) => { if (href) { box.current?.close(); router.push(href); } };
  return (
    <>
      <button type="button" className="find" aria-label="Find a machine or page" onClick={open}><Icon name="search" /><span>Find a machine or page</span><kbd>Ctrl K</kbd></button>
      <dialog ref={box} className="finder" aria-label="Find a machine or page" onClick={(e) => e.target === box.current && box.current?.close()}>
        <input autoFocus placeholder="Machine or page" aria-label="Machine or page" value={text} onChange={(e) => { setText(e.target.value); setAt(0); }} onKeyDown={(e) => {
          if (e.key === "ArrowDown") { e.preventDefault(); setAt((i) => Math.min(i + 1, hits.length - 1)); }
          if (e.key === "ArrowUp") { e.preventDefault(); setAt((i) => Math.max(i - 1, 0)); }
          if (e.key === "Enter") go(hits[at]?.href);
        }} />
        <ul>{hits.map((h, i) => <li key={h.href}><button type="button" className={i === at ? "on" : ""} onMouseEnter={() => setAt(i)} onClick={() => go(h.href)}>{h.name}<span>{h.note}</span></button></li>)}
          {!hits.length && <li className="none">Nothing has this name.</li>}</ul>
      </dialog>
    </>
  );
}
