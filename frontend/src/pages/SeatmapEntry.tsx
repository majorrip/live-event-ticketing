import { useCallback, useEffect, useState } from "react";
import { Link, Navigate } from "react-router-dom";
import { api, messageOf } from "../lib/api";
import type { ListedEvent } from "../lib/types";
import { Failed, Loading } from "../parts/common";

/** Where "Seatmap" in the navigation leads: the live map of the next event. */
export function SeatmapEntry() {
  const [events, setEvents] = useState<ListedEvent[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(() => {
    setError(null);
    api<ListedEvent[]>("/api/events").then(setEvents).catch((e: unknown) => setError(messageOf(e)));
  }, []);
  useEffect(load, [load]);
  if (error) return <Failed message={error} retry={load} />;
  if (!events) return <Loading what="the seat map" />;
  const next = events[0];
  if (next) return <Navigate to={`/events/${next.id}`} replace />;
  return <div className="state"><p>There is no upcoming event, so there is no seat map to show.</p><Link className="button" to="/">Back to the start</Link></div>;
}
