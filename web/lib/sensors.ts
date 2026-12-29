/** What a sensor measures, worked out from its name and unit: which icon it gets, and which part of the machine it sits on. */
export type Part = "motor" | "power" | "body" | "oil" | "tank" | "cooler" | "fan" | "outlet" | "inlet";

export function kindOf(name: string, unit = "", kind?: string): { icon: string; part: Part } {
  const n = name.toLowerCase().replaceAll("_", " "), u = unit.toLowerCase(), has = (r: RegExp) => r.test(n);
  if (has(/\bfan\b|blower/)) return { icon: "fan", part: "fan" };
  if (/^(kwh|mwh|wh|gj)$/.test(u) || has(/energy|kwh/)) return { icon: "energy", part: "power" };
  if (has(/vibrat|accel/) || /^(mm\/s|g|m\/s2|m\/s²)$/.test(u)) return { icon: "shake", part: has(/motor/) ? "motor" : "body" };
  if (has(/dew/)) return { icon: "liquid", part: "outlet" };
  if (/^(°?[cf]|k)$/.test(u) || has(/temp/)) return { icon: "heat", part: has(/motor|winding/) ? "motor" : has(/oil/) ? "oil" : has(/bearing|head|element/) ? "body" : has(/out|discharge|air/) ? "cooler" : has(/inlet|suction|ambient|room/) ? "inlet" : "cooler" };
  if (/^(bar|mbar|psi|kpa|mpa|pa)$/.test(u) || has(/press|\btp\d|\bdv\b/)) return { icon: "pressure", part: has(/inlet|suction/) ? "inlet" : has(/outlet|line|net|discharge/) ? "outlet" : has(/oil/) ? "oil" : "tank" };
  if (/^(a|ma|v|kv|kw|w|hz|kva)$/.test(u) || has(/current|voltage|power|motor|\brpm\b|speed|phase/) || u === "rpm") return { icon: "electric", part: has(/volt|supply/) ? "power" : "motor" };
  if (has(/oil|lubric/)) return { icon: "liquid", part: "oil" };
  if (has(/flow|water|level|coolant|air/) || /m³|m3|l\/|gpm|cfm/.test(u)) return { icon: "liquid", part: has(/inlet|suction/) ? "inlet" : "outlet" };
  if (/^(h|hours|min|s)$/.test(u) || has(/hours|runtime/)) return { icon: "time", part: "power" };
  if (kind === "switch") return { icon: "onoff", part: "body" };
  return { icon: "value", part: "body" };
}
