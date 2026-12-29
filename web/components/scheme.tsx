"use client";
import { type ReactNode, useLayoutEffect, useMemo, useRef, useState } from "react";
import type { Part } from "@/lib/sensors";

/* Flow diagrams of the machines, drawn with the symbols of ISO 10628 and ISO 1219, as on a plant drawing.
   Grey is normal. Only a part with an open machine alarm turns red. */

export type Shape = "compressor" | "pump" | "dryer" | "fan" | "other";

export function shapeOf(m: { type?: string | null; name: string }): Shape {
  for (const text of [m.type ?? "", m.name]) {
    const t = text.toLowerCase();
    if (/dryer|drier|desicc|filter/.test(t)) return "dryer";
    if (/pump/.test(t)) return "pump";
    if (/\bfan|blower|ventil/.test(t)) return "fan";
    if (/compress/.test(t)) return "compressor";
  }
  return "other";
}

/** The place of each part on the drawing, 1000 by 280. */
const SPOTS: Record<Shape, Record<Part, [number, number]>> = {
  compressor: { power: [64, 126], motor: [170, 112], body: [300, 112], inlet: [214, 242], oil: [470, 206], tank: [508, 120], cooler: [646, 96], fan: [646, 254], outlet: [850, 140] },
  pump: { power: [190, 46], motor: [360, 32], body: [378, 122], inlet: [272, 190], oil: [342, 122], tank: [600, 118], cooler: [390, 212], fan: [360, 32], outlet: [800, 190] },
  dryer: { power: [660, 176], motor: [760, 176], body: [370, 84], inlet: [150, 236], oil: [250, 236], tank: [510, 120], cooler: [576, 236], fan: [760, 236], outlet: [820, 34] },
  fan: { power: [64, 136], motor: [170, 122], body: [430, 78], inlet: [420, 240], oil: [282, 196], tank: [650, 74], cooler: [500, 206], fan: [470, 120], outlet: [820, 98] },
  other: { power: [64, 126], motor: [170, 112], body: [450, 70], inlet: [340, 236], oil: [430, 216], tank: [520, 70], cooler: [560, 216], fan: [600, 216], outlet: [800, 150] },
};

function Pipe({ d, run, thin, end }: { d: string; run?: boolean; thin?: boolean; end?: boolean }) {
  return <g className={thin ? "pipe thin" : "pipe"}><path d={d} markerEnd={end ? "url(#go)" : undefined} />{run && <path className="flow" d={d} />}</g>;
}
const Word = ({ x, y, children, left }: { x: number; y: number; children: ReactNode; left?: boolean }) => <text x={x} y={y} textAnchor={left ? "start" : "middle"}>{children}</text>;
const Meter = ({ x, y }: { x: number; y: number }) => <><rect x={x - 28} y={y - 24} width="56" height="48" rx="2" /><text className="in" x={x} y={y + 5} textAnchor="middle">kWh</text></>;
const Motor = ({ x, y, r = 38 }: { x: number; y: number; r?: number }) => <><circle cx={x} cy={y} r={r} /><text className="in big" x={x} y={y + 3} textAnchor="middle">M</text><text className="in" x={x} y={y + 21} textAnchor="middle">3~</text></>;
const Valve = ({ x, y }: { x: number; y: number }) => <path d={`M${x - 16} ${y - 11}L${x + 16} ${y + 11}V${y - 11}L${x - 16} ${y + 11}Z`} />;
const Vessel = ({ x, y, w, h }: { x: number; y: number; w: number; h: number }) => <path d={`M${x} ${y + 18}C${x} ${y - 6} ${x + w} ${y - 6} ${x + w} ${y + 18}V${y + h - 18}C${x + w} ${y + h + 6} ${x} ${y + h + 6} ${x} ${y + h - 18}Z`} />;
function Blades({ x, y, r, run }: { x: number; y: number; r: number; run?: boolean }) {
  return <><circle cx={x} cy={y} r={r} /><g className={run ? "spin" : undefined} style={{ transformOrigin: `${x}px ${y}px` }}>{[0, 120, 240].map((a) => <path key={a} className="blade" transform={`rotate(${a} ${x} ${y})`} d={`M${x} ${y}C${x - r * 0.5} ${y - r * 0.35} ${x - r * 0.35} ${y - r * 0.85} ${x} ${y - r * 0.86}C${x + r * 0.22} ${y - r * 0.6} ${x + r * 0.14} ${y - r * 0.3} ${x} ${y}Z`} />)}</g><circle className="hub" cx={x} cy={y} r={Math.max(2.5, r * 0.1)} /></>;
}

function Drawing({ shape, bad, run }: { shape: Shape; bad: Set<Part>; run: boolean }) {
  const G = ({ part, children }: { part: Part; children: ReactNode }) => <g className={bad.has(part) ? "eq bad" : "eq"}>{children}</g>;
  if (shape === "pump") return <>
    <G part="inlet"><path className="open" d="M60 104V230H164V104" /><path className="fluid" d="M61.5 140H162.5V228.5H61.5Z" /><path d="M61 140H163" /></G><Word x={112} y={252}>Tank</Word>
    <Pipe d="M164 190H322" run={run} /><G part="inlet"><Valve x={240} y={190} /></G><Word x={240} y={222}>Suction valve</Word>
    <Pipe d="M398 190H930" run={run} end /><G part="outlet"><Valve x={500} y={190} /></G><Word x={500} y={222}>Check valve</Word>
    <path className="wire" d="M218 70H322" /><G part="power"><Meter x={190} y={70} /></G><Word x={190} y={112}>Supply</Word>
    <path className="shaft" d="M356 108V152M364 108V152" /><G part="motor"><Motor x={360} y={70} /></G><Word x={412} y={74} left>Motor</Word><G part="body"><rect x="340" y="118" width="40" height="18" rx="1" /></G><Word x={390} y={132} left>Bearings</Word>
    <G part="body"><circle cx="360" cy="190" r="38" /><path d="M360 152L398 190L360 228" /></G><Word x={360} y={252}>Pump</Word>
    <path className="wire solid" d="M600 188V160" /><G part="tank"><circle cx="600" cy="140" r="21" /><text className="in" x="600" y="145" textAnchor="middle">PI</text></G><Word x={890} y={222}>Discharge</Word>
  </>;
  if (shape === "dryer") return <>
    <Pipe d="M90 226H338V196" run={run} /><Pipe d="M338 226H506V196" run={run} /><Pipe d="M338 66V34H930" run={run} end /><Pipe d="M506 66V34" run={run} />
    <G part="inlet"><Valve x={250} y={226} /></G><Word x={130} y={252}>Wet air</Word><Word x={422} y={252}>Change-over valve</Word><G part="oil"><Valve x={422} y={226} /></G>
    <G part="body"><Vessel x={300} y={62} w={76} h={138} /></G><G part="tank"><Vessel x={468} y={62} w={76} h={138} /></G>{[338, 506].map((x) => <g key={x} className="beads">{[0, 1, 2, 3, 4, 5].flatMap((r) => [0, 1, 2, 3].map((c) => <circle key={`${r}${c}`} cx={x - 24 + c * 16 + (r % 2 ? 0 : 0)} cy={92 + r * 16} r="2" />))}</g>)}
    <Word x={410} y={134}>Tower A</Word><Word x={580} y={134}>Tower B</Word><Pipe d="M736 206H604V226H506" thin run={run} />
    <path className="wire" d="M688 206H736" /><G part="power"><Meter x={660} y={152} /></G><path className="wire" d="M688 152H760V178" /><G part="fan"><Blades x={760} y={206} r={28} run={run} /></G><Word x={820} y={210} left>Purge blower</Word><Word x={880} y={62}>Dry air</Word>
  </>;
  if (shape === "fan") return <>
    <path className="wire" d="M92 160H132" /><G part="power"><Meter x={64} y={160} /></G><Word x={64} y={204}>Supply</Word><G part="motor"><Motor x={170} y={160} /></G><Word x={170} y={218}>Motor</Word>
    <path className="shaft" d="M208 156H392M208 164H392" /><G part="oil"><rect x="268" y="148" width="28" height="24" rx="1" /></G><Word x={282} y={136}>Bearings</Word>
    <G part="body"><path d="M548 74H470C414 74 380 112 380 160C380 208 418 240 466 240C516 240 548 204 548 160V126H640V74Z" /></G><G part="fan"><Blades x={464} y={158} r={52} run={run} /></G><Word x={464} y={264}>Fan</Word>
    <Pipe d="M640 100H930" run={run} end /><G part="tank"><rect x="680" y="82" width="34" height="36" rx="1" /><path d="M680 118L714 82" /></G><Word x={697} y={140}>Damper</Word><Word x={880} y={130}>Duct</Word>
  </>;
  if (shape === "other") return <>
    <path className="wire" d="M92 150H132" /><G part="power"><Meter x={64} y={150} /></G><Word x={64} y={194}>Supply</Word><G part="motor"><Motor x={170} y={150} /></G><Word x={170} y={208}>Motor</Word>
    <path className="shaft" d="M208 146H300M208 154H300" /><G part="body"><rect x="242" y="136" width="24" height="28" rx="1" /></G><Word x={254} y={124}>Coupling</Word>
    <G part="body"><rect x="300" y="78" width="360" height="144" rx="2" /><path d="M300 104H660" /></G><text className="in" x="480" y="168" textAnchor="middle">Machine</text><Pipe d="M660 150H930" run={run} end /><Word x={880} y={180}>Output</Word>
  </>;
  return <>
    <path className="wire" d="M92 150H132" /><G part="power"><Meter x={64} y={150} /></G><Word x={64} y={194}>Supply</Word>
    <Pipe d="M118 242H300V188" run={run} /><Pipe d="M338 150H388V104H434" run={run} /><Pipe d="M470 48V22H560V140H606" run={run} /><Pipe d="M686 140H930" run={run} end /><Pipe d="M470 232V262H328V178" thin run={run} />
    <path className="shaft" d="M208 146H262M208 154H262" /><rect className="link" x="228" y="138" width="14" height="24" /><G part="motor"><Motor x={170} y={150} /></G><Word x={170} y={208}>Motor</Word>
    <G part="body"><circle cx="300" cy="150" r="38" /><path d="M279 118L336 138M279 182L336 162" /></G><Word x={300} y={102}>Screw element</Word>
    <G part="inlet"><rect x="194" y="226" width="40" height="32" rx="1" /><path strokeDasharray="4 4" d="M214 227V257" /></G><Word x={214} y={276}>Air filter</Word>
    <G part="oil"><rect x="386" y="247" width="30" height="30" rx="1" /><path d="M386 277L416 247" /></G>
    <G part="tank"><Vessel x={432} y={46} w={76} h={188} /><path strokeDasharray="4 4" d="M432 84H508" /></G><g className={bad.has("oil") ? "eq bad" : "eq"}><path className="fluid" d="M433.500 180H506.500V215C506.500 238.500 433.500 238.500 433.500 215Z" /><path d="M433 180H507" /></g><Word x={522} y={176} left>Oil separator</Word><Word x={400} y={240}>Oil cooler</Word>
    <G part="cooler"><rect x="606" y="100" width="80" height="80" rx="1" /><path d="M606 140H620L628 118L640 162L652 118L664 162L672 140H686" /></G><Word x={694} y={124} left>Aftercooler</Word>
    <G part="fan"><Blades x={646} y={226} r={26} run={run} /></G><Word x={684} y={231} left>Cooling fan</Word>
    <G part="outlet"><Valve x={780} y={140} /></G><Word x={780} y={172}>Check valve</Word><Word x={890} y={172}>To the network</Word>
  </>;
}

/* ---------------------------------------------------------------- the diagram with a value at each sensor */

export type Pin = { name: string; label: string; value: string; tone: string; part: Part };
type Place = { left: number; top: number; line: string; x: number; y: number };
const GAP = 8, EDGE = 12, HIGH = 42, TOP = 62, MOST = 10;

export function Scheme({ shape, pins, bad, now, pick, label, run = false }: { shape: Shape; pins: Pin[]; bad: Set<Part>; now?: string; pick?: (name: string) => void; label: string; run?: boolean }) {
  const box = useRef<HTMLDivElement>(null), art = useRef<SVGSVGElement>(null);
  const [place, setPlace] = useState<Record<string, Place> | null>(null), [size, setSize] = useState(0);
  const list = useMemo(() => pins.slice(0, MOST), [pins]), key = list.map((p) => `${p.name}|${p.label}|${p.value}`).join("~");

  useLayoutEffect(() => {
    const watch = new ResizeObserver(() => setSize(box.current?.clientWidth ?? 0));
    if (box.current) watch.observe(box.current);
    document.fonts?.ready.then(() => setSize((n) => n + 0.01));
    return () => watch.disconnect();
  }, []);

  useLayoutEffect(() => {
    const b = box.current, d = art.current;
    if (!b || !d || b.clientWidth < 620 || !list.length) return setPlace(null);
    const W = b.clientWidth, k = Math.min(W / 1000, 1.05), x0 = (W - 1000 * k) / 2, H = TOP + 280 * k + TOP, used: Partial<Record<Part, number>> = {};
    const wide = Object.fromEntries([...b.querySelectorAll<HTMLElement>("[data-pin]")].map((e) => [e.dataset.pin!, e.offsetWidth]));
    const items = list.map((p) => { const [x, y] = SPOTS[shape][p.part], n = (used[p.part] = (used[p.part] ?? 0) + 1) - 1; return { p, w: Math.max(96, wide[p.name] ?? 120), x: x0 + (x + (n % 2 ? -1 : 1) * Math.ceil(n / 2) * 14) * k, y: TOP + y * k, low: y > 180, at: 0 }; });
    const full = (row: typeof items) => row.reduce((n, i) => n + i.w + GAP, 0) > W - 2 * EDGE;
    // a row that is too full gives its least important value to the other row
    const rows: [typeof items, typeof items] = [items.filter((i) => !i.low), items.filter((i) => i.low)];
    for (const r of [0, 1]) while (full(rows[r])) { const i = rows[r].pop()!; if (r === 0 && !full([...rows[1], i])) rows[1].push(i); else if (r === 1 && !full([...rows[0], i])) rows[0].push(i); }
    const out: Record<string, Place> = {};
    rows.forEach((row, r) => {
      row.sort((a, c) => a.x - c.x);
      let free = EDGE, end = W - EDGE;
      for (const i of row) { i.at = Math.max(free, i.x - i.w / 2); free = i.at + i.w + GAP; }
      for (const i of [...row].reverse()) { i.at = Math.min(i.at, end - i.w); end = i.at - GAP; }
      const edge = r ? H - HIGH - 8 : 8 + HIGH;
      // square corners only, each bend on its own level, so no line runs through another
      row.forEach((i, n) => {
        const from = Math.max(i.at + 10, Math.min(i.at + i.w - 10, i.x)), bend = r ? edge - 5 - (n % 3) * 4 : edge + 4 + (n % 3) * 4;
        out[i.p.name] = { left: i.at, top: r ? edge : 8, line: Math.abs(from - i.x) < 1 ? `M${from} ${edge}V${i.y}` : `M${from} ${edge}V${bend}H${i.x}V${i.y}`, x: i.x, y: i.y };
      });
    });
    setPlace(out);
    // the words of the labels decide their width
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, shape, size]);

  return (
    <div className={place ? "scheme placed" : "scheme"} ref={box}>
      <svg ref={art} className="plan-art" viewBox="0 0 1000 280" role="img" aria-label={label}><defs><marker id="go" viewBox="0 0 8 8" refX="5" refY="4" markerWidth="3.2" markerHeight="3.2" orient="auto"><path d="M0 0L8 4L0 8Z" /></marker></defs><Drawing shape={shape} bad={bad} run={run} /></svg>
      {place && <svg className="leads" aria-hidden="true">{list.map((p) => { const l = place[p.name]; return l && <g key={p.name} className={`${p.tone} ${p.name === now ? "sel" : ""}`}><path d={l.line} /><circle cx={l.x} cy={l.y} r="3.5" /></g>; })}</svg>}
      <div className="pins">{list.map((p) => { const at = place?.[p.name], T = pick ? "button" : "div"; return (
        <T key={p.name} {...(pick ? { type: "button" as const, "aria-pressed": p.name === now, onClick: () => pick(p.name) } : {})} data-pin={p.name} className={`pin ${p.tone} ${p.name === now ? "sel" : ""}`} style={place ? (at ? { left: at.left, top: at.top } : { display: "none" }) : undefined}><span>{p.label}</span><b>{p.value || "no reading"}</b></T>); })}</div>
    </div>
  );
}

/* ---------------------------------------------------------------- the same symbols, small, for lists */

export function Symbol({ m, tone = "", size = 20 }: { m: { type?: string | null; name: string }; tone?: string; size?: number }) {
  const s = shapeOf(m);
  return (
    <svg className={`symbol ${tone}`} width={size} height={size} viewBox="0 0 20 20" aria-hidden="true">
      {s === "compressor" ? <><circle cx="10" cy="10" r="8" /><path d="M5.200 3.600L17.700 7.700M5.200 16.400L17.700 12.300" /></> : s === "pump" ? <><circle cx="10" cy="10" r="8" /><path d="M10 2L18 10L10 18" /></>
        : s === "dryer" ? <><rect x="2.500" y="2" width="6" height="16" rx="3" /><rect x="11.500" y="2" width="6" height="16" rx="3" /></> : s === "fan" ? <><circle cx="10" cy="10" r="8" />{[0, 120, 240].map((a) => <path key={a} transform={`rotate(${a} 10 10)`} d="M10 10C6.500 8 7 3.800 10 3.500" />)}</>
        : <><rect x="2.500" y="4.500" width="15" height="11" /><path d="M2.500 8H17.500" /></>}
    </svg>
  );
}
