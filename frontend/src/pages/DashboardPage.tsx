import { useCallback, useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, messageOf } from "../lib/api";
import { bdt, dayLabel, plural, shortDateTime } from "../lib/format";
import type { BookingPage as Page, Day, Issue, OrganizerEvent, SectionReport } from "../lib/types";
import { Failed, Loading } from "../parts/common";
import { RevenueChart } from "../parts/RevenueChart";

/** Fetches again when `path` changes; keeps the old data on screen meanwhile. */
function useData<T>(path: string | null) {
  const [state, set] = useState<{ data: T | null; error: string | null; path: string | null }>({ data: null, error: null, path: null });
  const [turn, setTurn] = useState(0);
  useEffect(() => {
    if (!path) return;
    const abort = new AbortController();
    api<T>(path, { signal: abort.signal })
      .then((data) => set({ data, error: null, path }))
      .catch((e: unknown) => { if (!abort.signal.aborted) set({ data: null, error: messageOf(e), path }); });
    return () => abort.abort();
  }, [path, turn]);
  const reload = useCallback(() => setTurn((n) => n + 1), []);
  return { ...state, stale: state.path !== path, reload };
}

export function DashboardPage() {
  const events = useData<OrganizerEvent[]>("/api/organizer/events");
  const [query, setQuery] = useSearchParams();
  if (events.error) return <Failed message={events.error} retry={events.reload} />;
  if (!events.data) return <Loading what="your events" />;
  if (!events.data.length) return <div className="state"><p>You have no events yet.</p><Link className="button primary" to="/new-event">Add your first event</Link></div>;
  const event = events.data.find((e) => e.id === Number(query.get("event"))) ?? events.data[0]!;
  return (
    <div className="page">
      <header className="dash-head">
        <h1>Sales</h1>
        <label>Event
          <select value={event.id} onChange={(e) => setQuery({ event: e.target.value })}>
            {events.data.map((e) => <option key={e.id} value={e.id}>{e.name}</option>)}
          </select>
        </label>
      </header>
      <OnSale event={event} reload={events.reload} />
      <EventReport key={event.id} event={event} />
    </div>
  );
}

function OnSale({ event, reload }: { event: OrganizerEvent; reload: () => void }) {
  const [error, setError] = useState<string | null>(null);
  const flip = () => api(`/api/organizer/events/${event.id}/listed`, { body: { is_listed: !event.is_listed } })
    .then(() => { setError(null); reload(); })
    .catch((e: unknown) => setError(messageOf(e)));
  return (
    <div className="on-sale">
      <p role="status">
        {event.is_listed ? "Customers can see this event." : "This event is hidden from customers. Bookings made before stay valid."}
      </p>
      <button className="button small" onClick={() => void flip()}>{event.is_listed ? "Hide from customers" : "Show to customers"}</button>
      {error && <p className="hint hint-warn" role="alert">{error}</p>}
    </div>
  );
}

function EventReport({ event }: { event: OrganizerEvent }) {
  const today = new Date().toISOString().slice(0, 10);
  const [first, setFirst] = useState(event.first_sale ?? today);
  const [last, setLast] = useState(event.last_sale ?? today);
  const valid = Boolean(first && last && first <= last);
  const base = `/api/organizer/events/${event.id}`;
  const period = `first=${first}&last=${last}`;
  const daily = useData<{ days: Day[] }>(valid ? `${base}/daily?${period}` : null);
  const sections = useData<{ sections: SectionReport[]; unused_payments_returned: number }>(valid ? `${base}/sections?${period}` : null);
  const issues = useData<Issue[]>(`${base}/attention`);

  const days = daily.data?.days ?? [];
  const total = (key: "revenue" | "bookings" | "refunded") => days.reduce((sum, d) => sum + d[key], 0);

  return (
    <>
      <div className="period" role="group" aria-label="Business days in the event's time zone">
        <label>From<input type="date" value={first} onChange={(e) => setFirst(e.target.value)} /></label>
        <label>To<input type="date" value={last} onChange={(e) => setLast(e.target.value)} /></label>
        <Link to={`/events/${event.id}`}>Open the live seat map</Link>
      </div>
      {!valid && <p className="hint hint-warn" role="alert">The first day must be on or before the last day.</p>}

      {issues.data && issues.data.length > 0 && <Attention issues={issues.data} zone={event.timezone} reload={issues.reload} />}

      {daily.error ? <Failed message={daily.error} retry={daily.reload} /> : !daily.data ? <Loading what="sales" /> : (
        <div className={daily.stale ? "stale" : ""}>
          <dl className="figures">
            <div><dt>Revenue</dt><dd>BDT {bdt(total("revenue"))}</dd></div>
            <div><dt>Bookings</dt><dd>{total("bookings").toLocaleString("en-US")}</dd></div>
            <div><dt>Refunds for cancelled seats</dt><dd>BDT {bdt(total("refunded"))}</dd></div>
          </dl>
          <h2>Revenue per day</h2>
          {total("bookings") === 0 ? <p className="empty">No sales between these days. Choose a longer period.</p> : <RevenueChart days={days} />}
          <details>
            <summary>Show the days as a table</summary>
            <div className="table-box" tabIndex={0} role="region" aria-label="Revenue per day">
              <table>
                <thead><tr><th scope="col">Day</th><th scope="col">Bookings</th><th scope="col">Revenue, BDT</th><th scope="col">Refunds, BDT</th></tr></thead>
                <tbody>{days.map((d) => <tr key={d.day}><th scope="row">{dayLabel(d.day)}</th><td>{d.bookings}</td><td>{bdt(d.revenue)}</td><td>{bdt(d.refunded)}</td></tr>)}</tbody>
              </table>
            </div>
          </details>
        </div>
      )}

      <h2>Sections</h2>
      {sections.error ? <Failed message={sections.error} retry={sections.reload} /> : !sections.data ? <Loading what="sections" /> : (
        <div className="table-box" tabIndex={0} role="region" aria-label="Sections">
          <table className={sections.stale ? "stale" : ""}>
            <thead><tr><th scope="col">Section</th><th scope="col">Seats sold</th><th scope="col">Occupancy</th><th scope="col">Refunds paid, BDT</th></tr></thead>
            <tbody>
              {sections.data.sections.map((s) => (
                <tr key={s.name}>
                  <th scope="row">{s.name}</th>
                  <td>{s.sold.toLocaleString("en-US")} of {s.seats.toLocaleString("en-US")}</td>
                  <td><span className="meter" aria-hidden="true"><span style={{ width: `${s.occupancy}%` }} /></span>{s.occupancy}%</td>
                  <td>{bdt(s.refunds_paid)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <p className="fine">Sold in this period and not cancelled since.{sections.data && sections.data.unused_payments_returned > 0 && ` Unused payments sent back: BDT ${bdt(sections.data.unused_payments_returned)}.`}</p>

      <h2>Bookings</h2>
      {valid && <BookingTable key={period} base={base} period={period} zone={event.timezone} />}
    </>
  );
}

function Attention({ issues, zone, reload }: { issues: Issue[]; zone: string; reload: () => void }) {
  const [error, setError] = useState<string | null>(null);
  const refunded = (id: number) => api(`/api/organizer/payments/${id}/refunded`, { method: "POST" }).then(reload).catch((e: unknown) => setError(messageOf(e)));
  return (
    <section className="attention" aria-labelledby="attention">
      <h2 id="attention">{plural(issues.length, "payment needs", "payments need")} you</h2>
      <ul>
        {issues.map((i) => (
          <li key={i.id}>
            <p><strong>{i.status === "REFUND_DUE" ? `Refund BDT ${(i.received_bdt ?? 0).toLocaleString("en-US")} to ${i.email}` : `Wrong amount from ${i.email}`}</strong></p>
            <p>{i.note}</p>
            <p className="fine">Booking {i.booking}, payment {i.ref}{i.settled_at && `, ${shortDateTime(i.settled_at, zone)}`}</p>
            {i.status === "REFUND_DUE" && <button className="button small" onClick={() => void refunded(i.id)}>Mark as refunded</button>}
          </li>
        ))}
      </ul>
      {error && <p className="hint hint-warn" role="alert">{error}</p>}
    </section>
  );
}

function BookingTable({ base, period, zone }: { base: string; period: string; zone: string }) {
  const [typed, setTyped] = useState("");
  const [email, setEmail] = useState("");
  const [status, setStatus] = useState("");
  const [trail, setTrail] = useState<string[]>([]); // cursors of the pages before this one
  useEffect(() => {
    const timer = setTimeout(() => { setEmail(typed.trim()); }, 300);
    return () => clearTimeout(timer);
  }, [typed]);
  useEffect(() => setTrail([]), [email, status]);

  const query = new URLSearchParams({ email, status, cursor: trail.at(-1) ?? "" });
  const page = useData<Page>(`${base}/bookings?${period}&${query}`);
  const words: Record<string, string> = { PAID: "Paid", CANCELLED: "Cancelled" };

  return (
    <>
      <div className="filters">
        <label>Customer email<input type="search" value={typed} placeholder="Any part of the address" onChange={(e) => setTyped(e.target.value)} /></label>
        <label>Status
          <select value={status} onChange={(e) => setStatus(e.target.value)}>
            <option value="">All</option><option value="PAID">Paid</option>
            <option value="partly_cancelled">Paid, some seats cancelled</option><option value="CANCELLED">Fully cancelled</option>
          </select>
        </label>
      </div>
      {page.error ? <Failed message={page.error} retry={page.reload} /> : !page.data ? <Loading what="bookings" /> : page.data.results.length === 0 ? (
        <p className="empty">No bookings match. Change the search or the days.</p>
      ) : (
        <>
          <p role="status" className="fine">{page.data.total_is_minimum ? "More than " : ""}{plural(page.data.total, "booking")}</p>
          <div className={page.stale ? "table-box stale" : "table-box"} tabIndex={0} role="region" aria-label="Bookings">
            <table>
              <thead><tr><th scope="col">Booking</th><th scope="col">Customer</th><th scope="col">Seats</th><th scope="col">Paid at</th><th scope="col">Status</th><th scope="col">Paid, BDT</th><th scope="col">Refunded, BDT</th></tr></thead>
              <tbody>
                {page.data.results.map((b) => (
                  <tr key={b.id}>
                    <th scope="row">{b.reference}</th><td>{b.email}</td>
                    <td className="wrap">{b.seats.map((s, i) => <span key={s.seat}>{i > 0 && ", "}{s.cancelled ? <del aria-label={`${s.seat}, cancelled`}>{s.seat}</del> : s.seat}</span>)}</td>
                    <td>{shortDateTime(b.paid_at, zone)}</td><td>{words[b.status] ?? b.status}</td><td>{bdt(b.payable)}</td><td>{bdt(b.refunded)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="actions">
            <button className="button small" disabled={!trail.length || page.stale} onClick={() => setTrail(trail.slice(0, -1))}>Newer</button>
            <button className="button small" disabled={!page.data.next || page.stale} onClick={() => setTrail([...trail, page.data!.next!])}>Older</button>
          </div>
        </>
      )}
    </>
  );
}
