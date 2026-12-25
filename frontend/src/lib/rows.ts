/** Row names in order: A, B, C, then AA, AB. No I and no O, which look like 1 and 0. */
const LETTERS = "ABCDEFGHJKLMNPQRSTUVWXYZ";

export function rowNames(count: number, skip: number): string[] {
  return Array.from({ length: count }, (_, i) => {
    let n = i + skip;
    let name = "";
    do {
      name = LETTERS[n % LETTERS.length]! + name;
      n = Math.floor(n / LETTERS.length) - 1;
    } while (n >= 0);
    return name;
  });
}
