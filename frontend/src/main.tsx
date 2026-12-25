import "@fontsource-variable/anek-latin/wdth.css";
import { StrictMode, useCallback, useEffect, useState, type SyntheticEvent } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Link, Navigate, Route, Routes } from "react-router-dom";
import { api, messageOf, onSignedOut } from "./lib/api";
import { dateTime } from "./lib/format";
import type { EventSummary, User } from "./lib/types";
import { BookingPage, BookingsPage } from "./pages/BookingPage";
import { CheckoutPage } from "./pages/CheckoutPage";
import { DashboardPage } from "./pages/DashboardPage";
import { SeatMapPage } from "./pages/SeatMapPage";
import { Failed, Loading } from "./parts/common";
import "./styles.css";

function App() {
  const [user, setUser] = useState<User | null | undefined>(undefined);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(() => {
    setError(null);
    api<{ user: User | null }>("/api/session").then((s) => setUser(s.user)).catch((e: unknown) => setError(messageOf(e)));
  }, []);
  useEffect(() => {
    onSignedOut(() => setUser(null));
    load();
  }, [load]);

  if (error) return <Failed message={error} retry={load} />;
  if (user === undefined) return <Loading what="your account" />;
  if (user === null) return <SignIn onSignIn={setUser} />;

  const organizer = user.role === "organizer";
  const signOut = () => void api("/api/session", { method: "DELETE" }).finally(() => { setUser(null); load(); });
  return (
    <>
      <a className="skip" href="#main">Skip to content</a>
      <nav className="top" aria-label="Main">
        <Link to="/">{organizer ? "Sales" : "Events"}</Link>
        {!organizer && <Link to="/bookings">My bookings</Link>}
        <button onClick={signOut}>Sign out<span className="who"> {user.email}</span></button>
      </nav>
      <main id="main">
        <Routes>
          <Route path="/" element={organizer ? <DashboardPage /> : <EventsPage />} />
          <Route path="/events/:eventId" element={<SeatMapPage readOnly={organizer} />} />
          {!organizer && <Route path="/checkout/:id" element={<CheckoutPage />} />}
          {!organizer && <Route path="/bookings" element={<BookingsPage />} />}
          {!organizer && <Route path="/bookings/:id" element={<BookingPage />} />}
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </main>
    </>
  );
}

function SignIn({ onSignIn }: { onSignIn: (user: User) => void }) {
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  async function submit(e: SyntheticEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    setBusy(true);
    setError(null);
    try {
      const answer = await api<{ user: User }>("/api/session", { body: { email: form.get("email"), password: form.get("password") } });
      onSignIn(answer.user);
    } catch (e) {
      setError(messageOf(e));
      setBusy(false);
    }
  }
  return (
    <main className="sign-in">
      <h1>Sign in to choose your seats</h1>
      <form onSubmit={(e) => void submit(e)}>
        <label>Email<input name="email" type="email" autoComplete="username" required /></label>
        <label>Password<input name="password" type="password" autoComplete="current-password" required /></label>
        {error && <p className="hint hint-warn" role="alert">{error}</p>}
        <button className="button primary" disabled={busy}>Sign in</button>
      </form>
    </main>
  );
}

function EventsPage() {
  const [events, setEvents] = useState<EventSummary[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(() => {
    setError(null);
    api<EventSummary[]>("/api/events").then(setEvents).catch((e: unknown) => setError(messageOf(e)));
  }, []);
  useEffect(load, [load]);
  if (error) return <Failed message={error} retry={load} />;
  if (!events) return <Loading what="events" />;
  return (
    <div className="page narrow">
      <h1>Events</h1>
      {events.length === 0 && <p className="empty">Nothing is on sale right now. Come back soon.</p>}
      <ul className="cards">
        {events.map((e) => (
          <li key={e.id}><Link to={`/events/${e.id}`}><strong>{e.name}</strong><span>{dateTime(e.starts_at, e.timezone)}</span><span>{e.venue}</span></Link></li>
        ))}
      </ul>
    </div>
  );
}

createRoot(document.getElementById("root")!).render(
  <StrictMode><BrowserRouter><App /></BrowserRouter></StrictMode>,
);
