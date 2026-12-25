import { expect, it } from "vitest";
import { rowNames } from "./rows";

it("names rows without I and O and goes on after Z", () => {
  expect(rowNames(3, 0)).toEqual(["A", "B", "C"]);
  expect(rowNames(3, 7)).toEqual(["H", "J", "K"]);
  expect(rowNames(3, 23)).toEqual(["Z", "AA", "AB"]);
  const many = rowNames(1000, 0);
  expect(new Set(many).size).toBe(1000);
});
