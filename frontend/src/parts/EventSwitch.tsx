import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../lib/api";
import type { EventSummary, ListedEvent } from "../lib/types";

/** Moves between the live maps of the events. Not shown when there is nowhere else to go. */
export function EventSwitch({ current }: { current: EventSummary }) {
  const navigate = useNavigate();
  const [events, setEvents] = useState<EventSummary[]>([]);
  useEffect(() => {
    // Without the list the map still works, so a failure here needs no message.
    api<ListedEvent[]>("/api/events").then(setEvents).catch(() => undefined);
  }, []);
  const others = events.filter((e) => e.id !== current.id);
  if (!others.length) return null;
  const all = events.length === others.length ? [current, ...events] : events;
  return (
    <label className="switch">Event
      <select value={current.id} onChange={(e) => void navigate(`/events/${e.target.value}`)}>
        {all.map((e) => (
          <option key={e.id} value={e.id}>
            {e.name}, {new Intl.DateTimeFormat("en-GB", { timeZone: e.timezone, day: "numeric", month: "short" }).format(new Date(e.starts_at))}
          </option>
        ))}
      </select>
    </label>
  );
}
