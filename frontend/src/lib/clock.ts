/** The server's clock, estimated from the time it stamps on every answer. */
import { useEffect, useState } from "react";

let offset = 0;

export function learnServerTime(serverMs: number, sentAt: number, receivedAt: number): void {
  if (Number.isFinite(serverMs) && serverMs > 0) offset = serverMs - (sentAt + receivedAt) / 2;
}

export function serverNow(): number {
  return Date.now() + offset;
}

/** Re-renders the caller about four times a second with the current server time. */
export function useServerNow(active = true): number {
  const [now, setNow] = useState(serverNow);
  useEffect(() => {
    if (!active) return;
    const timer = setInterval(() => setNow(serverNow()), 250);
    return () => clearInterval(timer);
  }, [active]);
  return now;
}
