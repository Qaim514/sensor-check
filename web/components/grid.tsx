"use client";
import { type CSSProperties, type KeyboardEvent, type ReactNode, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { Icon } from "./icons";

export type Col<T> = {
  key: string; name: string;
  /** The width, as a grid track: "120px" or "minmax(160px, 1fr)". */
  w: string;
  cell: (r: T) => ReactNode;
  num?: boolean;
  /** Gives the value to sort by. A list that the server pages has none. */
  sort?: (r: T) => string | number | null | undefined;
  /** Leave the column out when the table is narrower than this. */
  from?: number;
};

type Props<T> = {
  label: string; rows: T[]; cols: Col<T>[]; id: (r: T) => string; pick?: (r: T) => void; picked?: string | null; tone?: (r: T) => string; empty: ReactNode;
  /** Asked for when the end of the list comes near. */
  more?: (() => void) | null; busy?: boolean; high?: string; tall?: number;
};
const ROW = 34, EXTRA = 12;

/** A table for lists of any length. Only the rows on screen are drawn. */
export function Grid<T>({ label, rows, cols, id, pick, picked, tone, empty, more, busy, high = "560px", tall = ROW }: Props<T>) {
  const box = useRef<HTMLDivElement>(null), [top, setTop] = useState(0), [size, setSize] = useState({ w: 1200, h: 560 }), [by, setBy] = useState<{ key: string; down: boolean } | null>(null);
  useLayoutEffect(() => { const el = box.current; if (!el) return; const watch = new ResizeObserver(() => setSize({ w: el.clientWidth, h: el.clientHeight })); watch.observe(el); return () => watch.disconnect(); }, []);
  const show = cols.filter((c) => !c.from || size.w >= c.from), col = by && cols.find((c) => c.key === by.key);
  const list = useMemo(() => {
    if (!col?.sort) return rows;
    const f = col.sort, k = by!.down ? -1 : 1;
    // rows without a value stay at the end, whichever way the list is sorted
    return rows.map((r) => [f(r), r] as const).sort(([a], [b]) => { const x = a === null || a === undefined || a === "", y = b === null || b === undefined || b === ""; return x || y ? +x - +y : (typeof a === "number" && typeof b === "number" ? a - b : String(a).localeCompare(String(b), "en", { numeric: true })) * k; }).map((x) => x[1]);
  }, [rows, col, by]);
  const first = Math.max(0, Math.floor(top / tall) - EXTRA), last = Math.min(list.length, Math.ceil((top + size.h) / tall) + EXTRA);
  useEffect(() => { if (more && !busy && last >= list.length - EXTRA) more(); }, [more, busy, last, list.length]);
  const at = picked ? list.findIndex((r) => id(r) === picked) : -1;
  function key(e: KeyboardEvent) {
    const step = { ArrowDown: 1, ArrowUp: -1, PageDown: 10, PageUp: -10 }[e.key];
    if (!step || !pick || !list.length) return;
    e.preventDefault();
    const n = Math.max(0, Math.min(list.length - 1, at + step)), el = box.current!, y = n * tall;
    pick(list[n]);
    if (y < el.scrollTop) el.scrollTop = y; else if (y + tall * 2 > el.scrollTop + el.clientHeight) el.scrollTop = y + tall * 2 - el.clientHeight;
  }
  const tracks = { gridTemplateColumns: show.map((c) => c.w).join(" ") } as CSSProperties;
  return (
    <div className="grid" ref={box} style={{ maxHeight: high }} role="table" aria-label={label} aria-rowcount={more ? -1 : list.length + 1} tabIndex={0} onKeyDown={key} onScroll={(e) => setTop(e.currentTarget.scrollTop)}>
      <div className="g-head" role="row" style={tracks}>{show.map((c) => <div key={c.key} role="columnheader" className={c.num ? "n" : ""} aria-sort={by?.key === c.key ? (by.down ? "descending" : "ascending") : undefined}>
        {c.sort ? <button type="button" onClick={() => setBy((b) => (b?.key !== c.key ? { key: c.key, down: !!c.num } : b.down === !!c.num ? { key: c.key, down: !c.num } : null))}>{c.name}{by?.key === c.key && <Icon name={by.down ? "below" : "up"} size={12} />}</button> : c.name || <span className="sr">Action</span>}</div>)}</div>
      {list.length ? <div className="g-body" role="rowgroup" style={{ height: list.length * tall }}>{list.slice(first, last).map((r, i) => { const k = id(r); return (
        <div key={k} role="row" aria-rowindex={first + i + 2} aria-selected={picked === undefined ? undefined : k === picked} className={`g-row ${pick ? "can" : ""} ${tone?.(r) ?? ""}`} style={{ ...tracks, top: (first + i) * tall, height: tall }} onClick={pick && ((e) => { if (!(e.target as HTMLElement).closest("a, button")) pick(r); })}>
          {show.map((c) => <div key={c.key} role="cell" className={c.num ? "n" : ""}>{c.cell(r)}</div>)}</div>); })}</div> : !busy && <div className="g-none">{empty}</div>}
      {busy && <p className="g-busy" role="status"><i className="busy" aria-hidden="true" />Loading</p>}
    </div>
  );
}
