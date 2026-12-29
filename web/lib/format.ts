/** Dates, numbers and names as people read them. Every time on screen is on the clock of the site, never on the clock of the browser. */

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
let zone = "UTC";
let shift = 0; // server clock minus browser clock
let parts: Intl.DateTimeFormat | null = null;

export function setClock(tz: string, serverNow: number) {
  if (tz !== zone || !parts) {
    zone = tz;
    parts = new Intl.DateTimeFormat("en-GB", { timeZone: tz, hourCycle: "h23", year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit" });
  }
  shift = serverNow - Date.now();
}

export const now = () => Date.now() + shift;

/** A UTC time in milliseconds as milliseconds on the wall clock of the site. */
export function wall(utc: number): number {
  if (!parts) return utc;
  const p: Record<string, number> = {};
  for (const x of parts.formatToParts(new Date(utc))) if (x.type !== "literal") p[x.type] = +x.value;
  return Date.UTC(p.year, p.month - 1, p.day, p.hour, p.minute, p.second);
}

const two = (n: number) => String(n).padStart(2, "0");
export const day = (w: number) => `${new Date(w).getUTCDate()} ${MONTHS[new Date(w).getUTCMonth()]}`;
export const clock = (w: number, seconds = false) => {
  const d = new Date(w);
  return `${two(d.getUTCHours())}:${two(d.getUTCMinutes())}${seconds ? `:${two(d.getUTCSeconds())}` : ""}`;
};
export const stamp = (w: number) => `${day(w)}, ${clock(w)}`;
export const stampYear = (w: number) => `${day(w)} ${new Date(w).getUTCFullYear()}, ${clock(w)}`;
export const span = (a: number, b: number) =>
  b - a < 60_000 ? stamp(a) : day(a) === day(b) ? `${stamp(a)} to ${clock(b)}` : `${stamp(a)} to ${stamp(b)}`;

export function lasts(seconds: number): string {
  const n = (x: number, d: number) => x.toFixed(d).replace(/\.0$/, "");
  if (seconds < 90) return `${n(seconds, 0)} s`;
  if (seconds < 5400) return `${n(seconds / 60, 0)} min`;
  if (seconds < 172_800) return `${n(seconds / 3600, 1)} hours`;
  return `${n(seconds / 86_400, 1)} days`;
}

export const ago = (utc: number | null | undefined) => (!utc ? "never" : now() - utc < 60_000 ? "just now" : `${lasts((now() - utc) / 1000)} ago`);

export function num(x: number | null | undefined): string {
  if (x === null || x === undefined || !Number.isFinite(x)) return "";
  const a = Math.abs(x);
  if (a >= 1000) return Math.round(x).toLocaleString("en");
  if (a >= 0.1 || a === 0) return String(+x.toFixed(a >= 10 ? 1 : 2));
  return String(+x.toPrecision(2));
}

export const whole = (x: number) => Math.round(x).toLocaleString("en");
export const plain = (x: number | null | undefined) => (x === null || x === undefined ? "" : String(+(+x).toPrecision(6)));
export const many = (n: number, one: string, more = `${one}s`) => `${n.toLocaleString("en")} ${n === 1 ? one : more}`;
export const clockOf = (minutes: number) => `${two(Math.floor(minutes / 60) % 24)}:${two(minutes % 60)}`;

const UNITS: Record<string, string> = { "°c": "c", "°f": "f", "%": "pct", "m³/h": "m3h" };

/** motor_current_A with unit A reads as "Motor current". */
export function pretty(name: string, unit = ""): string {
  if (!/[_]/.test(name)) return name;
  const words = name.split("_").filter(Boolean);
  const last = words[words.length - 1]?.toLowerCase();
  const u = unit.toLowerCase();
  if (words.length > 1 && last && (last === u || last === UNITS[u] || (!unit && /^(a|c|bar|kwh|kw|psi|v|hz|rpm|pct)$/.test(last)))) words.pop();
  const s = words.join(" ");
  return s.charAt(0).toUpperCase() + s.slice(1);
}

/** The same for names inside a sentence. */
export function said(text: string): string {
  return text.replace(/[A-Za-z0-9]+(?:_[A-Za-z0-9]+)+/g, (m, at: number) => {
    const p = pretty(m);
    return at === 0 || /[.:]\s$/.test(text.slice(0, at)) ? p : /^[A-Z][a-z]/.test(p) ? p.charAt(0).toLowerCase() + p.slice(1) : p;
  });
}

export const stateName = (s: string, only = false) => (s === "running" ? (only ? "Always" : "Running") : s.charAt(0).toUpperCase() + s.slice(1));
