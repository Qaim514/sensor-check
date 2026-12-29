"use client";
import type { Json } from "@/lib/api";

/** Names and units of the sensors, and which of them have a problem right now. */
export function about(names: string[], cfg: Json) {
  return Object.fromEntries(names.map((n) => [n, cfg.sensors[n]?.unit ?? ""])) as Record<string, string>;
}
export function kinds(names: string[], cfg: Json) {
  return Object.fromEntries(names.map((n) => [n, cfg.sensors[n]?.kind ?? "value"])) as Record<string, string>;
}

/** The sensors with a problem that reaches the newest readings. A spike or a reset is over at once. */
export function brokenNow(d: Json): Set<string> {
  const now = new Set<string>(d.faults.filter((f: Json) => f.end / 1e6 >= d.strip.end - 2 * 3_600_000 && !["spike", "reset", "balance", "expected"].includes(f.type)).map((f: Json) => f.sensor));
  return now.has("All sensors") ? new Set(d.names) : now;
}
