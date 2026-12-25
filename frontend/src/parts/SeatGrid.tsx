import { memo, useEffect, useLayoutEffect, useRef, useState, type KeyboardEvent } from "react";
import { bdt } from "../lib/format";
import { stateAt } from "../lib/seatmap";
import type { Section } from "../lib/types";

export type Look = "free" | "held" | "sold" | "mine" | "selected";

const WORDS: Record<Look, string> = {
  free: "free",
  held: "being bought by someone else",
  sold: "sold",
  mine: "held by you",
  selected: "selected",
};

/** Every state has its own shape and symbol, not only its own colour. */
export function SeatMark({ look, number }: { look: Look; number: number }) {
  if (look === "sold")
    return <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M4 4l8 8M12 4l-8 8" /></svg>;
  if (look === "held")
    return <svg viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="8" r="5.5" /><path d="M8 5v3.2l2 1.3" /></svg>;
  if (look === "selected")
    return (
      <>
        <svg viewBox="0 0 16 16" className="tick" aria-hidden="true"><path d="M3.5 8.5l3 3 6-7" /></svg>
        {number}
      </>
    );
  return <>{number}</>;
}

interface Props {
  sections: Section[];
  selected: ReadonlySet<string>;
  mine: ReadonlySet<string>;
  now: number;
  count: number;
  disabled: boolean;
  onToggle: (seat: string, look: Look) => void;
  onSuggest: (section: string) => void;
}

/** Arrow keys move between seats, so the whole map is a single Tab stop. */
function moveFocus(event: KeyboardEvent<HTMLElement>, setActive: (seat: string) => void) {
  const from = (event.target as HTMLElement).closest<HTMLElement>("[data-seat]");
  if (!from) return;
  const all = [...event.currentTarget.querySelectorAll<HTMLElement>("[data-seat]")];
  const row = Number(from.dataset.row);
  const position = Number(from.dataset.position);
  const inRow = (r: number) => all.filter((s) => Number(s.dataset.row) === r);
  let to: HTMLElement | undefined;
  if (event.key === "ArrowRight") to = inRow(row).find((s) => Number(s.dataset.position) > position);
  else if (event.key === "ArrowLeft") to = inRow(row).findLast((s) => Number(s.dataset.position) < position);
  else if (event.key === "Home") to = inRow(row)[0];
  else if (event.key === "End") to = inRow(row).at(-1);
  else if (event.key === "ArrowUp" || event.key === "ArrowDown") {
    // Rows are centred, so "above" is measured on the screen and not by seat number.
    const x = from.getBoundingClientRect().left;
    const distance = (s: HTMLElement) => Math.abs(s.getBoundingClientRect().left - x);
    to = inRow(row + (event.key === "ArrowUp" ? -1 : 1)).sort((a, b) => distance(a) - distance(b))[0];
  } else return;
  event.preventDefault();
  if (!to) return;
  setActive(to.dataset.seat!);
  to.focus();
}

export const SeatGrid = memo(function SeatGrid(p: Props) {
  const [active, setActive] = useState<string | null>(null);
  const tabStop = active ?? p.sections[0]?.rows[0]?.seats[0]?.seat;
  let rowNumber = 0;
  return (
    <div className="house" onKeyDown={(e) => moveFocus(e, setActive)}>
      <div className="stage"><span>Stage</span></div>
      {p.sections.map((section) => {
        const seats = section.rows.flatMap((r) => r.seats);
        const free = seats.filter((s) => stateAt(s, p.now) === "free").length;
        return (
          <section key={section.name} className="block" aria-labelledby={`s-${section.name}`}>
            <header>
              <h2 id={`s-${section.name}`}>{section.name}</h2>
              <p>
                <strong>BDT {bdt(section.price)}</strong> {free ? `${free} free` : "Sold out"}
              </p>
              <button className="button small" disabled={p.disabled || !free} onClick={() => p.onSuggest(section.name)}>
                {p.count === 1 ? "Pick a seat" : `Pick ${p.count} together`}
              </button>
            </header>
            <Scroller>
              {section.rows.map((row) => {
                const index = rowNumber++;
                return (
                  <div className="row" key={row.label} role="group" aria-label={`Row ${row.label}, ${section.name}`}>
                    <span className="row-label" aria-hidden="true">{row.label}</span>
                    {row.seats.map((seat, i) => {
                      const state = stateAt(seat, p.now);
                      const look: Look = p.mine.has(seat.seat) ? "mine" : p.selected.has(seat.seat) ? "selected" : state;
                      const gap = i > 0 && seat.position - row.seats[i - 1]!.position > 1;
                      return (
                        <button
                          key={seat.seat}
                          type="button"
                          className={`seat ${look}${gap ? " after-aisle" : ""}`}
                          data-seat={seat.seat}
                          data-row={index}
                          data-position={seat.position}
                          tabIndex={seat.seat === tabStop ? 0 : -1}
                          aria-pressed={look === "selected"}
                          aria-disabled={look !== "free" && look !== "selected"}
                          aria-label={`${seat.seat}, ${section.name}, ${bdt(section.price)} taka, ${WORDS[look]}`}
                          onFocus={() => setActive(seat.seat)}
                          onClick={() => p.onToggle(seat.seat, look)}
                        >
                          <SeatMark look={look} number={seat.number} />
                        </button>
                      );
                    })}
                  </div>
                );
              })}
            </Scroller>
          </section>
        );
      })}
    </div>
  );
});

/** Scrolls sideways when the rows are wider than the screen, and starts at the centre seats. */
function Scroller({ children }: { children: React.ReactNode }) {
  const box = useRef<HTMLDivElement>(null);
  const [wide, setWide] = useState(false);
  useLayoutEffect(() => {
    const el = box.current;
    if (el) el.scrollLeft = (el.scrollWidth - el.clientWidth) / 2;
  }, []);
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const observer = new ResizeObserver(() => setWide(el.scrollWidth > el.clientWidth + 1));
    observer.observe(el);
    return () => observer.disconnect();
  }, []);
  return (
    <>
      <div className="rows" ref={box}><div className="rows-inner">{children}</div></div>
      {wide && <p className="swipe">Swipe sideways to see the whole row</p>}
    </>
  );
}

export function Legend() {
  const items: [Look, string][] = [
    ["free", "Free"],
    ["selected", "Your choice"],
    ["held", "Someone is paying"],
    ["sold", "Sold"],
  ];
  return (
    <ul className="legend" aria-label="What the seats mean">
      {items.map(([look, text]) => (
        <li key={look}><span className={`seat ${look}`} aria-hidden="true"><SeatMark look={look} number={7} /></span>{text}</li>
      ))}
    </ul>
  );
}
