/** The seat map state and how live changes apply to it. Pure, so it can be tested. */
import type { CatchUp, NumberedChange, Seat, SeatMapData, SeatState } from "./types";

export function applyChanges(map: SeatMapData, changes: NumberedChange[]): SeatMapData {
  const latest = new Map<string, Pick<Seat, "state" | "until">>();
  let seq = map.seq;
  for (const step of changes) {
    if (step.seq <= seq) continue; // already have it
    seq = step.seq;
    for (const c of step.changes) latest.set(c.seat, { state: c.state, until: c.until });
  }
  if (seq === map.seq) return map;
  return {
    ...map,
    seq,
    sections: map.sections.map((section) => ({
      ...section,
      rows: section.rows.map((row) =>
        row.seats.some((s) => latest.has(s.seat))
          ? { ...row, seats: row.seats.map((s) => ({ ...s, ...latest.get(s.seat) })) }
          : row,
      ),
    })),
  };
}

/** One live message. `gap` means at least one message before it was lost. */
export function receive(map: SeatMapData, message: NumberedChange): { map: SeatMapData; gap: boolean } {
  if (message.seq > map.seq + 1) return { map, gap: true };
  return { map: applyChanges(map, [message]), gap: false };
}

export function catchUp(map: SeatMapData, answer: CatchUp): SeatMapData {
  if ("changes" in answer) return applyChanges(map, answer.changes);
  return answer.map.seq >= map.seq ? answer.map : map;
}

/** An expired hold is free at once, without waiting for a message about it. */
export function stateAt(seat: Seat, now: number): SeatState {
  return seat.state === "held" && seat.until && Date.parse(seat.until) <= now ? "free" : seat.state;
}
