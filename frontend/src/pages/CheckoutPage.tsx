import { useCallback, useEffect, useState, type SyntheticEvent } from "react";
import { Link, Navigate, useNavigate, useParams } from "react-router-dom";
import { api, messageOf } from "../lib/api";
import { useServerNow } from "../lib/clock";
import { bdt, dateTime } from "../lib/format";
import type { Booking } from "../lib/types";
import { Breakdown, Countdown, couponMessage, Failed, Loading, Notice } from "../parts/common";

export function CheckoutPage() {
  const id = useParams().id!;
  const navigate = useNavigate();
  const now = useServerNow();
  const [booking, setBooking] = useState<Booking | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [coupon, setCoupon] = useState("");

  const load = useCallback(() => {
    setError(null);
    api<Booking>(`/api/bookings/${id}`)
      .then((b) => { setBooking(b); setCoupon(b.coupon); })
      .catch((e: unknown) => setError(messageOf(e)));
  }, [id]);
  useEffect(load, [load]);

  if (error) return <Failed message={error} retry={load} />;
  if (!booking) return <Loading what="your booking" />;

  const ends = Date.parse(booking.hold_expires_at);
  const left = ends - now;
  if (booking.status !== "HELD") return <Navigate to={`/bookings/${id}`} replace />;
  if (left <= 0)
    return (
      <div className="page narrow">
        <Notice tone="warn" title="Your hold has ended">
          <p>
            The time to pay is over, so your seats are free for everyone again. You have not been charged.
            They may still be there if you are quick.
          </p>
          <div className="actions">
            <Link className="button primary" to={`/events/${booking.event.id}`}>Choose seats again</Link>
            {booking.payment && <Link className="button" to={`/bookings/${id}`}>I have already paid</Link>}
          </div>
        </Notice>
      </div>
    );

  const run = async (action: () => Promise<void>) => {
    setBusy(true);
    setProblem(null);
    try {
      await action();
    } catch (e) {
      setProblem(messageOf(e));
      setBusy(false);
    }
  };
  const applyCoupon = (e: SyntheticEvent) => {
    e.preventDefault();
    void run(async () => {
      setBooking(await api<Booking>(`/api/bookings/${id}/coupon`, { body: { coupon } }));
      setBusy(false);
    });
  };
  const pay = () => run(async () => {
    const { pay_url } = await api<{ pay_url: string }>(`/api/bookings/${id}/pay`, { method: "POST" });
    window.location.assign(pay_url);
  });
  const release = () => run(async () => {
    await api(`/api/bookings/${id}/release`, { method: "POST" });
    await navigate(`/events/${booking.event.id}`);
  });
  const started = booking.payment?.status === "PENDING";

  return (
    <div className="page narrow">
      <h1>Pay for your seats</h1>
      <p className="lead">{booking.event.name}, {dateTime(booking.event.starts_at, booking.event.timezone)}</p>
      <Countdown left={left} total={ends - Date.parse(booking.created_at)} />
      {booking.payment?.status === "FAILED" && (
        <Notice tone="warn"><p>The last payment did not go through. You have not been charged. Try again while the time is running.</p></Notice>
      )}
      {booking.payment?.status === "AMOUNT_MISMATCH" && (
        <Notice tone="warn"><p>We received a different amount than expected, so your booking is not confirmed. The organizer can see this payment.</p></Notice>
      )}
      <ul className="lines">
        {booking.seats.map((s) => (
          <li key={s.seat}>
            <strong>{s.seat}</strong><span>{s.section}</span><span className="num">BDT {bdt(s.list_price)}</span>
          </li>
        ))}
      </ul>
      <form className="coupon" onSubmit={applyCoupon}>
        <label htmlFor="coupon">Coupon code</label>
        <div>
          <input id="coupon" value={coupon} maxLength={40} autoComplete="off" autoCapitalize="characters" disabled={started}
            aria-describedby="coupon-result" onChange={(e) => setCoupon(e.target.value)} />
          <button className="button" disabled={busy || started || coupon.trim().toUpperCase() === booking.coupon}>Apply</button>
        </div>
        <p id="coupon-result" role="status">{started ? "Payment has started, so the price is locked." : couponMessage(booking.price)}</p>
      </form>
      <Breakdown price={booking.price} />
      {problem && <p className="hint hint-warn" role="alert">{problem}</p>}
      <div className="actions">
        <button className="button primary" disabled={busy} onClick={() => void pay()}>Pay BDT {bdt(booking.price.payable)}</button>
        <button className="button" disabled={busy} onClick={() => void release()}>Give the seats back</button>
      </div>
    </div>
  );
}
