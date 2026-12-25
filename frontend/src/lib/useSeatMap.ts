/** Loads the seat map and keeps it correct through lost messages and lost connections. */
import { useCallback, useEffect, useRef, useState } from "react";
import { api, messageOf } from "./api";
import { learnServerTime } from "./clock";
import { catchUp, receive } from "./seatmap";
import type { CatchUp, NumberedChange, SeatMapData } from "./types";

export type Link = "connecting" | "live" | "reconnecting";
type Message =
  | { type: "hello" | "pong"; seq: number; server_time: number }
  | ({ type: "seats" } & NumberedChange);

const PING_EVERY = 5_000;
const PONG_WITHIN = 4_000;
const RETRY = [500, 1_000, 2_000, 4_000, 8_000];

export function useSeatMap(eventId: number) {
  const [map, setMap] = useState<SeatMapData | null>(null);
  const [link, setLink] = useState<Link>("connecting");
  const [error, setError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  const current = useRef<SeatMapData | null>(null);

  const reload = useCallback(() => {
    setError(null);
    setAttempt((n) => n + 1);
  }, []);

  useEffect(() => {
    let stopped = false;
    let socket: WebSocket | null = null;
    let failures = 0;
    let retryTimer = 0;
    let pingTimer = 0;
    let pongTimer = 0;
    let catching = false;

    const update = (next: SeatMapData) => {
      if (stopped || next === current.current) return;
      current.current = next;
      setMap(next);
    };

    /** Ask for everything after the last version we have. Repeats until nothing is missing. */
    const fillGap = async () => {
      if (catching || !current.current) return;
      catching = true;
      try {
        const answer = await api<CatchUp>(`/api/events/${eventId}/changes?after=${current.current.seq}`);
        update(catchUp(current.current, answer));
        if (!stopped && socket?.readyState === WebSocket.OPEN) setLink("live");
      } catch {
        socket?.close(); // reconnecting starts the catch-up again
      } finally {
        catching = false;
      }
    };

    const onMessage = (message: Message) => {
      const have = current.current;
      if (!have) return;
      if (message.type === "seats") {
        const { map: next, gap } = receive(have, message);
        update(next);
        if (gap) void fillGap();
        return;
      }
      clearTimeout(pongTimer);
      learnServerTime(message.server_time, Date.now(), Date.now());
      if (message.seq > have.seq) void fillGap();
      else setLink("live");
    };

    const connect = () => {
      if (stopped) return;
      const scheme = location.protocol === "https:" ? "wss" : "ws";
      const ws = new WebSocket(`${scheme}://${location.host}/ws/events/${eventId}`);
      socket = ws;
      ws.onmessage = (event: MessageEvent<string>) => {
        failures = 0;
        onMessage(JSON.parse(event.data) as Message);
      };
      ws.onopen = () => {
        clearInterval(pingTimer);
        pingTimer = window.setInterval(() => {
          if (ws.readyState !== WebSocket.OPEN) return;
          ws.send('{"type":"ping"}');
          clearTimeout(pongTimer);
          // A dead line does not close by itself. No answer means it is gone.
          pongTimer = window.setTimeout(() => lost(ws), PONG_WITHIN);
        }, PING_EVERY);
      };
      ws.onclose = (event) => {
        if (event.code === 4401 || event.code === 4404) {
          stopped = true;
          setError("You cannot open this seat map. Sign in again.");
        }
        lost(ws);
      };
    };

    const lost = (ws: WebSocket) => {
      if (stopped || ws !== socket) return;
      socket = null;
      ws.close();
      clearInterval(pingTimer);
      clearTimeout(pongTimer);
      setLink("reconnecting");
      const wait = RETRY[Math.min(failures++, RETRY.length - 1)]!;
      // The random part keeps thousands of browsers from coming back in the same instant.
      retryTimer = window.setTimeout(connect, wait * (0.5 + Math.random() / 2));
    };

    const onOffline = () => socket && lost(socket);
    const onOnline = () => {
      failures = 0;
      clearTimeout(retryTimer);
      if (!socket) connect();
    };

    current.current = null;
    setMap(null);
    api<SeatMapData>(`/api/events/${eventId}/map`)
      .then((loaded) => {
        update(loaded);
        connect();
      })
      .catch((e: unknown) => !stopped && setError(messageOf(e)));
    window.addEventListener("offline", onOffline);
    window.addEventListener("online", onOnline);
    return () => {
      stopped = true;
      window.removeEventListener("offline", onOffline);
      window.removeEventListener("online", onOnline);
      clearTimeout(retryTimer);
      clearInterval(pingTimer);
      clearTimeout(pongTimer);
      socket?.close();
    };
  }, [eventId, attempt]);

  return { map, link, error, reload };
}
