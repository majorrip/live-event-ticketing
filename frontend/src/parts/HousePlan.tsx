const WIDTH = 320;
const HEIGHT = 150;
const MAX_ROWS = 24;
const TONES = ["#f5b01c", "#f7d58c", "#b9cdd3", "#7f9ea8"];

/** The event's own seating plan as its picture: one dot per seat, one arc per row, one tone per
 *  section. Two events only look the same if their venues are the same. */
export function HousePlan({ plan }: { plan: number[][] }) {
  const rows = plan.flatMap((section, s) => section.map((seats) => ({ seats, tone: TONES[s % TONES.length]! }))).slice(0, MAX_ROWS);
  const widest = Math.max(1, ...rows.map((r) => r.seats));
  const pitch = Math.min(15, (WIDTH - 40) / widest);
  const step = Math.min(13, 100 / Math.max(1, rows.length));
  const dot = Math.min(pitch, step) * 0.62;
  return (
    <svg className="house-plan" viewBox={`0 0 ${WIDTH} ${HEIGHT}`} aria-hidden="true">
      <path d={`M${WIDTH / 2 - 70} 0 Q${WIDTH / 2} 34 ${WIDTH / 2 + 70} 0 Z`} fill="#fbfdfd" />
      {rows.map((row, i) => {
        const half = ((row.seats - 1) * pitch) / 2;
        const y = 34 + i * step;
        const sag = (half / WIDTH) * 24;
        // Zero-length dashes with round ends draw as dots; pathLength spaces them exactly.
        return (
          <path key={i} d={`M${WIDTH / 2 - half} ${y - sag / 2} Q${WIDTH / 2} ${y + sag} ${WIDTH / 2 + half + 0.01} ${y - sag / 2}`}
            pathLength={Math.max(1, row.seats - 1)} strokeDasharray="0 1" stroke={row.tone}
            strokeWidth={dot} strokeLinecap="round" fill="none" />
        );
      })}
    </svg>
  );
}
