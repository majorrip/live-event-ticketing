import { useState } from "react";
import { bdt, dayLabel, plural } from "../lib/format";
import type { Day } from "../lib/types";

const HEIGHT = 180;
const compact = new Intl.NumberFormat("en-US", { notation: "compact" });

/** A round number at or above `value`: 1, 2, 2.5 or 5 times a power of ten. */
function niceTop(value: number): number {
  const power = 10 ** Math.floor(Math.log10(value));
  return ([1, 2, 2.5, 5, 10].find((m) => m * power >= value) ?? 10) * power;
}

export function RevenueChart({ days }: { days: Day[] }) {
  const [active, setActive] = useState<number | null>(null);
  const top = niceTop(Math.max(...days.map((d) => d.revenue)) / 100) * 100;
  const shown = active === null ? null : days[active];
  const every = Math.ceil(days.length / 4);
  const move = (step: number) => setActive(Math.max(0, Math.min(days.length - 1, (active ?? -1) + step)));

  return (
    <figure className="chart">
      <figcaption aria-live="polite">
        {shown ? <><strong>BDT {bdt(shown.revenue)}</strong> on {dayLabel(shown.day)}, {plural(shown.bookings, "booking")}</> : "Point at a day, or use the arrow keys, to see its numbers."}
      </figcaption>
      <div className="plot" style={{ height: HEIGHT }} tabIndex={0} role="group"
        aria-label={`Bar chart of revenue for ${days.length} days. Use the left and right arrow keys.`}
        onKeyDown={(e) => { if (e.key === "ArrowRight") { e.preventDefault(); move(1); } if (e.key === "ArrowLeft") { e.preventDefault(); move(-1); } }}
        onPointerLeave={() => setActive(null)}>
        {[1, 0.5].map((part) => (
          <div className="grid-line" key={part} style={{ bottom: `${part * 100}%` }}><span>{compact.format((top * part) / 100)}</span></div>
        ))}
        <div className="bars" style={{ gap: days.length > 60 ? 1 : 2 }}>
          {days.map((d, i) => (
            <div key={d.day} className={i === active ? "slot active" : "slot"} onPointerEnter={() => setActive(i)} onPointerDown={() => setActive(i)}>
              <div className="bar" style={{ height: `${(d.revenue / top) * 100}%` }} />
            </div>
          ))}
        </div>
      </div>
      <div className="days" aria-hidden="true">
        {days.map((d, i) => i % every === 0 && <span key={d.day} style={{ left: `${((i + 0.5) / days.length) * 100}%` }}>{dayLabel(d.day)}</span>)}
      </div>
    </figure>
  );
}
