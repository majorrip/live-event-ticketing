const whole = new Intl.NumberFormat("en-US");

/** 722000 -> "7,220"; 732605 -> "7,326.05" */
export function bdt(poisha: number): string {
  const sign = poisha < 0 ? "−" : "";
  const value = Math.abs(poisha);
  const rest = value % 100;
  const main = whole.format(Math.trunc(value / 100));
  return `${sign}${main}${rest ? "." + String(rest).padStart(2, "0") : ""}`;
}

/** Always two decimals, for columns that must add up. */
export function bdtExact(poisha: number): string {
  const text = bdt(poisha);
  return text.includes(".") ? text : `${text}.00`;
}

export function dateTime(iso: string, timeZone: string): string {
  return new Intl.DateTimeFormat("en-GB", {
    timeZone, weekday: "short", day: "numeric", month: "long", year: "numeric",
    hour: "2-digit", minute: "2-digit",
  }).format(new Date(iso));
}

export function shortDateTime(iso: string, timeZone: string): string {
  return new Intl.DateTimeFormat("en-GB", {
    timeZone, day: "numeric", month: "short", hour: "2-digit", minute: "2-digit",
  }).format(new Date(iso));
}

export function dayLabel(day: string): string {
  return new Intl.DateTimeFormat("en-GB", { timeZone: "UTC", day: "numeric", month: "short" }).format(
    new Date(`${day}T00:00:00Z`),
  );
}

export function countdown(ms: number): string {
  const seconds = Math.max(0, Math.ceil(ms / 1000));
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
}

export function list(items: string[]): string {
  return items.length < 2 ? (items[0] ?? "") : `${items.slice(0, -1).join(", ")} and ${items.at(-1)}`;
}

export function plural(n: number, one: string, many = `${one}s`): string {
  return `${whole.format(n)} ${n === 1 ? one : many}`;
}
