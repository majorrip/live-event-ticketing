import { useCallback, useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api, messageOf } from "../lib/api";
import { useServerNow } from "../lib/clock";
import { bdt, bdtExact, countdown, dateTime, list, plural, shortDateTime } from "../lib/format";
import type { Booking } from "../lib/types";
import { Breakdown, Failed, Loading, Notice } from "../parts/common";

export function BookingPage() {
  const id = useParams().id!;
  const [booking, setBooking] = useState<Booking | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    api<Booking>(`/api/bookings/${id}`)
      .then((b) => { setBooking(b); setError(null); })
      .catch((e: unknown) => setError(messageOf(e)));
  }, [id]);
  useEffect(load, [load]);

  // The browser never decides that a booking is paid. It asks until the webhook has done it.
  // Held with a finished payment is news on its way too: never stop asking there.
  const waiting = booking?.payment?.status === "PENDING" ||
    (booking?.status === "HELD" && booking.payment?.status === "SUCCEEDED") ||
    (booking?.status === "PAID" && booking.seats.some((s) => !s.cancelled && !s.ticket));
  useEffect(() => {
    if (!waiting) return;
    const timer = setInterval(load, 1500);
    return () => clearInterval(timer);
  }, [waiting, load]);

  if (!booking) return error ? <Failed message={error} retry={load} /> : <Loading what="your booking" />;
  return (
    <div className="page narrow">
      <h1>{booking.event.name}</h1>
      <p className="lead">{dateTime(booking.event.starts_at, booking.event.timezone)}. Booking {booking.reference}</p>
      <Status booking={booking} />
      {(booking.status === "PAID" || booking.status === "CANCELLED") && <Seats booking={booking} onChange={setBooking} />}
      <h2>Price</h2>
      <Breakdown price={booking.price} />
      <p><Link to="/bookings">All my bookings</Link></p>
    </div>
  );
}

function Status({ booking }: { booking: Booking }) {
  const now = useServerNow(booking.status === "HELD");
  const seats = list(booking.seats.map((s) => s.seat));
  const again = <Link className="button primary" to={`/events/${booking.event.id}`}>Choose seats again</Link>;
  const payment = booking.payment;
  const left = Date.parse(booking.hold_expires_at) - now;

  if (payment?.status === "REFUND_DUE" || payment?.status === "REFUNDED") {
    const amount = `BDT ${(payment.received_bdt ?? 0).toLocaleString("en-US")}`;
    const refund = payment.status === "REFUNDED"
      ? `The organizer has sent your ${amount} back.`
      : `You get the full ${amount} back. The organizer has been told to refund it, and you do not have to do anything.`;
    if (booking.status === "PAID" || booking.status === "CANCELLED")
      return <Notice tone="info" title="You paid twice"><p>Your booking is safe. We received a second payment for it. {refund}</p></Notice>;
    return (
      <Notice tone="warn" title="Your payment came after the hold ended">
        <p>{seats} had already gone to someone else, so we could not give you these seats. {refund}</p>
        {again}
      </Notice>
    );
  }
  switch (booking.status) {
    case "PAID":
      return <Notice tone="good" title="You are going!"><p>Paid. {booking.seats.some((s) => !s.cancelled && !s.ticket) ? "Your tickets are being made." : "Show the ticket code of each seat at the door."}</p></Notice>;
    case "CANCELLED":
      return <Notice tone="info" title="This booking is cancelled"><p>All seats were cancelled. The refund for each seat is listed below.</p>{again}</Notice>;
    case "RELEASED":
      return <Notice tone="info" title="You gave these seats back"><p>{seats} went back on sale. You have not been charged.</p>{again}</Notice>;
    case "EXPIRED":
      return payment?.status === "PENDING" ? (
        <Notice tone="warn" title="Your hold ended before we heard from the bank">
          <p>If you did pay, keep this page open. You get your seats if they are still free, or your money back in full if they are not.</p>
          <p>If you did not pay, nothing was charged.</p>
          {again}
        </Notice>
      ) : (
        <Notice tone="warn" title="Your hold has ended">
          <p>{seats} are free for everyone again. {payment?.status === "AMOUNT_MISMATCH" ? "We received a wrong amount for this booking; the organizer can see it." : "You have not been charged."}</p>
          {again}
        </Notice>
      );
    case "HELD":
      if (payment?.status === "PENDING")
        return (
          <Notice tone="info" title="Waiting for the bank">
            <p>This page updates by itself when the payment is confirmed. We keep {seats} for you for {countdown(left)}.</p>
            <Link className="button" to={`/checkout/${booking.id}`}>Back to payment</Link>
          </Notice>
        );
      return (
        <Notice tone="warn" title={payment?.status === "FAILED" ? "The payment did not go through" : "Not paid yet"}>
          <p>We still keep {seats} for you for {countdown(left)}.{payment?.status === "FAILED" && " You have not been charged."}</p>
          <Link className="button primary" to={`/checkout/${booking.id}`}>{payment ? "Try the payment again" : "Go to checkout"}</Link>
        </Notice>
      );
  }
}

function Seats({ booking, onChange }: { booking: Booking; onChange: (b: Booking) => void }) {
  const [chosen, setChosen] = useState<string[]>([]);
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<{ tone: "good" | "warn"; text: string } | null>(null);
  const active = booking.seats.filter((s) => !s.cancelled);
  const refund = active.filter((s) => chosen.includes(s.seat)).reduce((sum, s) => sum + (s.refund_if_cancelled_now ?? 0), 0);

  async function cancel() {
    setBusy(true);
    try {
      const answer = await api<{ refunded: number; booking: Booking }>(`/api/bookings/${booking.id}/cancel`, { body: { seats: chosen } });
      setResult({ tone: "good", text: `Cancelled ${list(chosen)}. You get BDT ${bdt(answer.refunded)} back.` });
      setChosen([]);
      onChange(answer.booking);
    } catch (e) {
      setResult({ tone: "warn", text: messageOf(e) });
    }
    setConfirming(false);
    setBusy(false);
  }

  return (
    <>
      <h2>Tickets</h2>
      <ul className="tickets">
        {booking.seats.map((s) => (
          <li key={s.seat} className={s.cancelled ? "ticket void" : "ticket"}>
            <strong className="ticket-seat">{s.seat}</strong>
            <span>{s.section}</span>
            <span className="ticket-code">
              {s.cancelled ? `Cancelled, BDT ${bdtExact(s.refunded ?? 0)} refunded` : (s.ticket ?? "Ticket is being made")}
            </span>
          </li>
        ))}
      </ul>
      {active.length > 0 && (
        <details className="cancel">
          <summary>Cancel seats</summary>
          <p>
            Today you get {booking.refund_percent_now}% of the price you paid for each seat. The service fee and VAT are not refunded.
          </p>
          <fieldset disabled={busy || confirming}>
            <legend>Seats to cancel</legend>
            {active.map((s) => (
              <label key={s.seat} className="check">
                <input type="checkbox" checked={chosen.includes(s.seat)}
                  onChange={(e) => setChosen(e.target.checked ? [...chosen, s.seat] : chosen.filter((x) => x !== s.seat))} />
                <span>{s.seat}</span>
                <span className="num">BDT {bdtExact(s.refund_if_cancelled_now ?? 0)} back</span>
              </label>
            ))}
          </fieldset>
          {confirming ? (
            <div className="actions" role="group" aria-label="Confirm">
              <p>Cancel {list(chosen)} and get BDT {bdtExact(refund)} back? You cannot undo this.</p>
              <button className="button danger" autoFocus disabled={busy} onClick={() => void cancel()}>Cancel {plural(chosen.length, "seat")}</button>
              <button className="button" disabled={busy} onClick={() => setConfirming(false)}>Keep {chosen.length > 1 ? "them" : "it"}</button>
            </div>
          ) : (
            <button className="button" disabled={!chosen.length} onClick={() => setConfirming(true)}>
              {chosen.length ? `Cancel ${plural(chosen.length, "seat")}, BDT ${bdtExact(refund)} back` : "Choose seats to cancel"}
            </button>
          )}
        </details>
      )}
      {result && <p className={`hint hint-${result.tone}`} role="status">{result.text}</p>}
    </>
  );
}

const WORD: Record<Booking["status"], string> = {
  HELD: "Not paid yet", PAID: "Paid", EXPIRED: "Hold ended", RELEASED: "Given back", CANCELLED: "Cancelled",
};

export function BookingsPage() {
  const [bookings, setBookings] = useState<Booking[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(() => {
    setError(null);
    api<Booking[]>("/api/bookings").then(setBookings).catch((e: unknown) => setError(messageOf(e)));
  }, []);
  useEffect(load, [load]);
  if (error) return <Failed message={error} retry={load} />;
  if (!bookings) return <Loading what="your bookings" />;
  return (
    <div className="page narrow">
      <h1>My bookings</h1>
      {bookings.length === 0 && (
        <Notice tone="info" title="No bookings yet"><p>Pick an event and choose your seats. Your tickets will be here.</p><Link className="button primary" to="/">See events</Link></Notice>
      )}
      <ul className="cards">
        {bookings.map((b) => (
          <li key={b.id}>
            <Link to={`/bookings/${b.id}`}>
              <strong>{b.event.name}</strong>
              <span>{list(b.seats.filter((s) => !s.cancelled || b.status === "CANCELLED").map((s) => s.seat))}</span>
              <span>{WORD[b.status]}, BDT {bdt(b.price.payable)}, {shortDateTime(b.created_at, b.event.timezone)}</span>
            </Link>
          </li>
        ))}
      </ul>
    </div>
  );
}
