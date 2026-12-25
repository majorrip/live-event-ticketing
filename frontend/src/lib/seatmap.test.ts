import { describe, expect, it } from "vitest";
import { bdt, bdtExact, countdown } from "./format";
import { applyChanges, catchUp, receive, stateAt } from "./seatmap";
import type { SeatMapData } from "./types";

const seat = (label: string, position: number) => ({
  seat: label, number: position, position, state: "free" as const, until: null,
});
const map: SeatMapData = {
  event: { id: 1, name: "", venue: "", starts_at: "", timezone: "UTC" },
  max_seats: 6, hold_seconds: 480, sales_open: true, seq: 5, my_hold: null,
  sections: [{ name: "S", price: 1, rows: [{ label: "A", seats: [seat("A-1", 1), seat("A-2", 2)] }] }],
};
const sold = (seq: number, label: string) => ({
  seq, changes: [{ seat: label, state: "sold" as const, until: null }],
});
const state = (m: SeatMapData, i: number) => m.sections[0]!.rows[0]!.seats[i]!.state;

describe("live seat map", () => {
  it("applies the next message", () => {
    const { map: next, gap } = receive(map, sold(6, "A-1"));
    expect([gap, next.seq, state(next, 0), state(next, 1)]).toEqual([false, 6, "sold", "free"]);
  });

  it("notices a hole and changes nothing until it is filled", () => {
    const result = receive(map, sold(8, "A-1"));
    expect(result).toEqual({ map, gap: true });
  });

  it("ignores repeated and old messages", () => {
    expect(receive(map, sold(5, "A-1"))).toEqual({ map, gap: false });
    expect(receive(map, sold(2, "A-1")).map).toBe(map);
  });

  it("catches up on 20 missed messages, last one wins", () => {
    const changes = Array.from({ length: 20 }, (_, i) => ({
      seq: 6 + i,
      changes: [{ seat: "A-1", state: i % 2 ? ("free" as const) : ("sold" as const), until: null }],
    }));
    const next = catchUp(map, { seq: 25, changes });
    expect([next.seq, state(next, 0)]).toEqual([25, "free"]);
  });

  it("takes a full map, but never an older one", () => {
    const newer = applyChanges(map, [sold(6, "A-2")]);
    expect(catchUp(map, { seq: 6, map: newer })).toBe(newer);
    expect(catchUp(newer, { seq: 5, map })).toBe(newer);
  });

  it("frees an expired hold by itself", () => {
    const held = { ...seat("A-1", 1), state: "held" as const, until: "2027-01-01T00:00:00Z" };
    const end = Date.parse(held.until);
    expect([stateAt(held, end - 1), stateAt(held, end)]).toEqual(["held", "free"]);
  });
});

it("formats money and time", () => {
  expect([bdt(722000), bdt(732605), bdtExact(4000), bdt(-150)]).toEqual(["7,220", "7,326.05", "40.00", "−1.50"]);
  expect([countdown(480_000), countdown(59_001), countdown(-5)]).toEqual(["8:00", "1:00", "0:00"]);
});
