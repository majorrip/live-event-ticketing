import "@fontsource-variable/anek-latin/wdth.css";
import { StrictMode, useCallback, useEffect, useState, type ReactElement } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Link, Navigate, Route, Routes, useLocation } from "react-router-dom";
import { api, messageOf, onSignedOut } from "./lib/api";
import { bdt, dateTime } from "./lib/format";
import type { ListedEvent, User } from "./lib/types";
import { BookingPage, BookingsPage } from "./pages/BookingPage";
import { CheckoutPage } from "./pages/CheckoutPage";
import { DashboardPage } from "./pages/DashboardPage";
import { SeatMapPage } from "./pages/SeatMapPage";
import { Failed, Loading } from "./parts/common";
import { SignInForm } from "./parts/SignInForm";
import "./styles.css";

function App() {
  const [user, setUser] = useState<User | null | undefined>(undefined);
  const [error, setError] = useState<string | null>(null);
  const location = useLocation();
  const load = useCallback(() => {
    setError(null);
    api<{ user: User | null }>("/api/session").then((s) => setUser(s.user)).catch((e: unknown) => setError(messageOf(e)));
  }, []);
  useEffect(() => {
    onSignedOut(() => setUser(null));
    load();
  }, [load]);

  if (error) return <Failed message={error} retry={load} />;
  if (user === undefined) return <Loading what="the page" />;

  const organizer = user?.role === "organizer";
  const customer = user?.role === "customer";
  const signOut = () => void api("/api/session", { method: "DELETE" })
    // A full load, so that nothing of this account stays in memory.
    .finally(() => window.location.assign("/"));
  const here = encodeURIComponent(location.pathname);
  // A booking link opened while signed out leads to sign-in, and from there back to the booking.
  const mine = (page: ReactElement) =>
    customer ? page : <Navigate to={user ? "/" : `/sign-in?next=${here}`} replace />;
  return (
    <>
      <a className="skip" href="#main">Skip to content</a>
      <nav className="top" aria-label="Main">
        <Link to="/">{organizer ? "Sales" : "Events"}</Link>
        {customer && <Link to="/bookings">My bookings</Link>}
        {user
          ? <button onClick={signOut}>Sign out<span className="who"> {user.email}</span></button>
          : location.pathname !== "/sign-in" && <Link className="right" to={`/sign-in?next=${here}`}>Sign in</Link>}
      </nav>
      <main id="main">
        <Routes>
          <Route path="/" element={organizer ? <DashboardPage /> : <EventsPage />} />
          <Route path="/sign-in" element={<SignInPage user={user} onSignIn={setUser} />} />
          <Route path="/events/:eventId" element={<SeatMapPage user={user} onSignIn={setUser} />} />
          <Route path="/checkout/:id" element={mine(<CheckoutPage />)} />
          <Route path="/bookings" element={mine(<BookingsPage />)} />
          <Route path="/bookings/:id" element={mine(<BookingPage />)} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </main>
    </>
  );
}

function SignInPage({ user, onSignIn }: { user: User | null; onSignIn: (user: User) => void }) {
  const next = new URLSearchParams(useLocation().search).get("next") ?? "/";
  // Only a path of this site, never "//elsewhere.example" from a crafted link.
  if (user) return <Navigate to={/^\/(?![/\\])/.test(next) ? next : "/"} replace />;
  return (
    <div className="sign-in">
      <h1>Sign in</h1>
      <SignInForm onSignIn={onSignIn} />
    </div>
  );
}

function EventsPage() {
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
    <div className="page narrow">
      <h1>Upcoming events</h1>
      <p className="lead">Look at the seats freely. You sign in when you want to hold some.</p>
      {events.length === 0 && <p className="empty">Nothing is on sale right now. Come back soon.</p>}
      <ul className="cards">
        {events.map((e) => (
          <li key={e.id}><Link to={`/events/${e.id}`}><strong>{e.name}</strong><span>{dateTime(e.starts_at, e.timezone)}</span><span>{e.venue}</span>{e.price_from !== null && <span className="from">Seats from BDT {bdt(e.price_from)}</span>}</Link></li>
        ))}
      </ul>
    </div>
  );
}

createRoot(document.getElementById("root")!).render(
  <StrictMode><BrowserRouter><App /></BrowserRouter></StrictMode>,
);
