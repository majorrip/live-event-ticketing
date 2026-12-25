import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, messageOf } from "../lib/api";
import { bdt } from "../lib/format";
import type { ListedEvent } from "../lib/types";
import { Failed, Loading } from "../parts/common";
import { HousePlan } from "../parts/HousePlan";

export function EventsPage() {
  const [events, setEvents] = useState<ListedEvent[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(() => {
    setError(null);
    api<ListedEvent[]>("/api/events").then(setEvents).catch((e: unknown) => setError(messageOf(e)));
  }, []);
  useEffect(load, [load]);
  if (error) return <Failed message={error} retry={load} />;
  if (!events) return <Loading what="events" />;
  return (
    <div className="page">
      <h1>Upcoming events</h1>
      <p className="lead">Look at the seats freely. You sign in when you want to hold some.</p>
      {events.length === 0 && <p className="empty">Nothing is on sale right now. Come back soon.</p>}
      <ul className="events">
        {events.map((e) => <li key={e.id}><EventCard event={e} /></li>)}
      </ul>
    </div>
  );
}

function EventCard({ event }: { event: ListedEvent }) {
  const part = (options: Intl.DateTimeFormatOptions) =>
    new Intl.DateTimeFormat("en-GB", { timeZone: event.timezone, ...options }).format(new Date(event.starts_at));
  const total = event.plan.flat().reduce((sum, n) => sum + n, 0);
  const few = event.seats_left > 0 && event.seats_left <= total / 10;
  return (
    <article className="event-card">
      <HousePlan plan={event.plan} />
      <div className="event-body">
        <time className="event-date" dateTime={event.starts_at}>
          <strong>{part({ day: "numeric" })}</strong>
          <span>{part({ month: "short" })}</span>
        </time>
        <div className="event-what">
          {/* The link stretches over the whole card, and screen readers hear only its name. */}
          <h2><Link to={`/events/${event.id}`}>{event.name}</Link></h2>
          <p>{part({ weekday: "long", hour: "2-digit", minute: "2-digit" })}</p>
          <p>{event.venue}</p>
        </div>
        <div className="event-sale">
          {event.seats_left > 0 ? (
            <>
              {event.price_from !== null && <strong>From BDT {bdt(event.price_from)}</strong>}
              <span className={few ? "few" : ""}>{few ? `Only ${event.seats_left}` : event.seats_left.toLocaleString("en-US")} seats left</span>
            </>
          ) : (
            <><strong>Sold out</strong><span>Seats can come back</span></>
          )}
        </div>
      </div>
    </article>
  );
}
