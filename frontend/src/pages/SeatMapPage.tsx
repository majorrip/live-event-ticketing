import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api, ApiError, messageOf } from "../lib/api";
import { useServerNow } from "../lib/clock";
import { bdt, countdown, dateTime, list, plural } from "../lib/format";
import { stateAt } from "../lib/seatmap";
import type { Booking, Quote, User, Violation } from "../lib/types";
import { useSeatMap } from "../lib/useSeatMap";
import { Breakdown, Failed, Loading } from "../parts/common";
import { EventSwitch } from "../parts/EventSwitch";
import { Legend, SeatGrid, type Look } from "../parts/SeatGrid";
import { SignInForm } from "../parts/SignInForm";

interface Props { user: User | null; onSignIn: (user: User) => void }

/** The key starts every event afresh: chosen seats never carry over to another event. */
export function SeatMapPage(props: Props) {
  const eventId = Number(useParams().eventId);
  return <EventSeatMap key={eventId} eventId={eventId} {...props} />;
}

function EventSeatMap({ eventId, user, onSignIn }: Props & { eventId: number }) {
  const readOnly = user?.role === "organizer";
  const navigate = useNavigate();
  const { map, link, error, reload } = useSeatMap(eventId);
  // Whole seconds are enough here and spare the grid three of four renders.
  const now = Math.floor(useServerNow() / 1000) * 1000;

  const [selected, setSelected] = useState<string[]>([]);
  const [count, setCount] = useState(2);
  const [message, setMessage] = useState<{ tone: "warn" | "info"; text: string } | null>(null);
  const [quote, setQuote] = useState<{ for: string; data: Quote } | null>(null);
  const [holding, setHolding] = useState(false);
  const signIn = useRef<HTMLDialogElement>(null);
  const attempt = useRef<{ seats: string; key: string } | null>(null);
  const suggestion = useRef<{ for: string; index: number }>({ for: "", index: 0 });

  const states = useMemo(() => {
    const all = new Map<string, string>();
    for (const s of map?.sections ?? []) for (const r of s.rows) for (const seat of r.seats) all.set(seat.seat, stateAt(seat, now));
    return all;
  }, [map, now]);

  const hold = map?.my_hold && Date.parse(map.my_hold.hold_expires_at) > now ? map.my_hold : null;
  // The hold in `map` is from page load; if it was paid or released since, its seats say so.
  const mine = useMemo(
    () => new Set(hold?.seats.filter((s) => states.get(s) === "held") ?? []),
    [hold, states],
  );

  // Someone took a selected seat: say which one, keep the rest.
  useEffect(() => {
    if (holding || !map) return;
    const lost = selected.filter((s) => states.get(s) !== "free");
    if (!lost.length) return;
    const kept = selected.filter((s) => !lost.includes(s));
    setSelected(kept);
    setMessage({
      tone: "warn",
      text: `${list(lost)} ${lost.length > 1 ? "were" : "was"} just taken by someone else. ` +
        (kept.length ? `You still have ${list(kept)}.` : "Choose another seat."),
    });
  }, [states, selected, holding, map]);

  // Price and rules come from the server, so the browser never has its own version of either.
  const wanted = selected.join(" ");
  useEffect(() => {
    if (!wanted) return;
    const abort = new AbortController();
    const timer = setTimeout(() => {
      api<Quote>(`/api/events/${eventId}/quote`, { body: { seats: wanted.split(" ") }, signal: abort.signal })
        .then((data) => setQuote({ for: wanted, data }))
        .catch(() => undefined); // holding checks everything again
    }, 120);
    return () => {
      clearTimeout(timer);
      abort.abort();
    };
    // map.seq: a change next to the selection can create or remove a lonely seat.
  }, [wanted, eventId, map?.seq]);

  const maxSeats = map?.max_seats ?? 0;
  const toggle = useCallback((seat: string, look: Look) => {
    if (readOnly) return;
    if (look === "sold") return setMessage({ tone: "info", text: `${seat} is sold.` });
    if (look === "held") return setMessage({ tone: "info", text: `Someone is paying for ${seat}. It becomes free if they do not finish.` });
    if (look === "mine") return setMessage({ tone: "info", text: `${seat} is already held for you.` });
    setMessage(null);
    setSelected((old) => {
      if (old.includes(seat)) return old.filter((s) => s !== seat);
      if (old.length >= maxSeats) {
        setMessage({ tone: "warn", text: `You can book at most ${maxSeats} seats at once. Remove one first.` });
        return old;
      }
      return [...old, seat];
    });
  }, [maxSeats, readOnly]);

  const suggest = useCallback(async (section: string) => {
    try {
      const { options } = await api<{ options: string[][] }>(
        `/api/events/${eventId}/suggest?count=${count}&section=${encodeURIComponent(section)}`,
      );
      const id = `${section}/${count}`;
      // Pressing again offers the next best seats.
      const index = suggestion.current.for === id ? suggestion.current.index + 1 : 0;
      suggestion.current = { for: id, index };
      const pick = options[index % options.length];
      if (!pick) {
        setMessage({ tone: "warn", text: `No ${count} seats side by side are left in ${section}. Try fewer seats or another section.` });
        return;
      }
      setSelected(pick);
      setMessage({ tone: "info", text: `Selected ${list(pick)}. Press again for other seats.` });
      document.querySelector(`[data-seat="${CSS.escape(pick[Math.floor(pick.length / 2)]!)}"]`)
        ?.scrollIntoView({ block: "center", inline: "center" });
    } catch (e) {
      setMessage({ tone: "warn", text: messageOf(e) });
    }
  }, [eventId, count]);

  async function holdSeats() {
    setHolding(true);
    setMessage(null);
    // The same choice keeps its key, so a retry after a lost answer cannot hold twice.
    if (attempt.current?.seats !== wanted) attempt.current = { seats: wanted, key: crypto.randomUUID() };
    try {
      const booking = await api<Booking>("/api/holds", { body: { event: eventId, seats: selected }, key: attempt.current.key });
      if (booking.status === "HELD") return void navigate(`/checkout/${booking.id}`);
      attempt.current = null; // an old hold for the same choice that is over by now
      setMessage({ tone: "warn", text: "That hold has ended. Press Hold again to start a new one." });
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) {
        setHolding(false);
        return signIn.current?.showModal(); // the session ended in the meantime
      }
      if (e instanceof ApiError && e.status !== 0) attempt.current = null;
      const taken = e instanceof ApiError ? e.violations.filter((v) => v.rule === "SEAT_TAKEN").flatMap((v) => v.seats) : [];
      if (taken.length) {
        const kept = selected.filter((s) => !taken.includes(s));
        setSelected(kept);
        setMessage({ tone: "warn", text: `${messageOf(e)} ${kept.length ? `You still have ${list(kept)}.` : "Choose another seat."}` });
      } else {
        if (e instanceof ApiError && e.violations.length) setQuote({ for: wanted, data: { price: quote?.data.price ?? null, violations: e.violations } });
        else setMessage({ tone: "warn", text: messageOf(e) });
      }
    }
    setHolding(false);
  }

  /** Signing in happens on top of the map, so the chosen seats stay and are held right after. */
  function signedIn(who: User) {
    signIn.current?.close();
    onSignIn(who);
    if (who.role === "customer") void holdSeats();
  }

  if (error) return <Failed message={error} retry={reload} />;
  if (!map) return <Loading what="the seat map" />;

  const fresh = quote?.for === wanted ? quote.data : null;
  const violations: Violation[] = fresh?.violations.filter((v) => v.rule !== "SEAT_TAKEN") ?? [];
  const allGone = [...states.values()].every((s) => s !== "free");

  return (
    <div className="map-page">
      <header className="event-head">
        <div>
          <h1>{map.event.name}</h1>
          <p>{dateTime(map.event.starts_at, map.event.timezone)}</p>
        </div>
        <p className={`link link-${link}`} role="status">
          {link === "live" ? "Live" : link === "connecting" ? "Connecting" : "Reconnecting. Seats may be out of date."}
        </p>
      </header>
      <EventSwitch current={map.event} />

      {hold && mine.size > 0 && (
        <div className="strip">
          <span>You are holding {list([...mine])} for <strong>{countdown(Date.parse(hold.hold_expires_at) - now)}</strong></span>
          <Link className="button small" to={`/checkout/${hold.id}`}>Go to checkout</Link>
        </div>
      )}
      {readOnly && <div className="strip">You are signed in as an organizer. You can watch the seats here, but only customers can book.</div>}
      {!map.sales_open && <div className="strip">Ticket sales for this event have ended.</div>}
      {map.sales_open && allGone && <div className="strip">Every seat is taken right now. Seats come back here when a hold ends or a booking is cancelled.</div>}

      {!readOnly && map.sales_open && (
        <div className="finder">
          <span id="how-many">How many seats?</span>
          <div className="stepper" role="group" aria-labelledby="how-many">
            <button aria-label="One seat fewer" disabled={count <= 1} onClick={() => setCount(count - 1)}>−</button>
            <output aria-live="polite">{count}</output>
            <button aria-label="One seat more" disabled={count >= maxSeats} onClick={() => setCount(count + 1)}>+</button>
          </div>
          <p>Let us pick seats together in a section below, or tap seats yourself.</p>
        </div>
      )}

      <div className="map-body">
        <div>
          <SeatGrid
            sections={map.sections} selected={new Set(selected)} mine={mine} now={now} count={count}
            disabled={readOnly || !map.sales_open} onToggle={toggle} onSuggest={(s) => void suggest(s)}
          />
          <Legend />
        </div>

        {!readOnly && (
          <aside className="tray" aria-label="Your seats">
            <div className="tray-message" aria-live="polite">
              {message && <p className={`hint hint-${message.tone}`}>{message.text}</p>}
              {selected.length > 0 && violations.map((v) => (
                <p key={v.message} className="hint hint-warn">
                  {v.message}
                  {v.rule === "LONELY_SEAT" && selected.length < maxSeats && (
                    <button className="button small" onClick={() => setSelected([...selected, ...v.seats])}>Add {list(v.seats)}</button>
                  )}
                </p>
              ))}
            </div>
            {selected.length === 0 ? (
              <p className="tray-empty">No seats chosen yet.</p>
            ) : (
              <>
                <ul className="chips">
                  {selected.map((s) => (
                    <li key={s}><button aria-label={`Remove ${s}`} onClick={() => setSelected(selected.filter((x) => x !== s))}>{s}<span aria-hidden="true">×</span></button></li>
                  ))}
                </ul>
                {fresh?.price && (
                  <details className="tray-price">
                    <summary>
                      <span>{plural(selected.length, "seat")}, all fees included</span>
                      <strong>BDT {bdt(fresh.price.payable)}</strong>
                    </summary>
                    <Breakdown price={fresh.price} />
                  </details>
                )}
                <button className="button primary" disabled={holding || violations.length > 0} onClick={() => (user ? void holdSeats() : signIn.current?.showModal())}>
                  {holding ? "Holding your seats" : `Hold ${plural(selected.length, "seat")} for ${Math.round(map.hold_seconds / 60)} minutes`}
                </button>
                {!user && <p className="fine">You sign in first. Your choice stays.</p>}
              </>
            )}
          </aside>
        )}
      </div>

      <dialog ref={signIn} className="dialog" aria-labelledby="sign-in-title">
        <h2 id="sign-in-title">Sign in to hold {list(selected) || "seats"}</h2>
        <p className="fine">Your seats are held for {Math.round(map.hold_seconds / 60)} minutes as soon as you are signed in.</p>
        <SignInForm onSignIn={signedIn} />
        <button className="button" onClick={() => signIn.current?.close()}>Back to the seats</button>
      </dialog>
    </div>
  );
}
