import { useEffect, useRef, useState, type ReactNode, type SyntheticEvent } from "react";
import { useNavigate } from "react-router-dom";
import { api, ApiError, messageOf } from "../lib/api";
import { plural } from "../lib/format";
import { rowNames } from "../lib/rows";
import type { EventDefaults, EventSummary } from "../lib/types";
import { Failed, Loading } from "../parts/common";
import { HousePlan } from "../parts/HousePlan";

/** Inputs hold text; the server checks it and turns it into numbers. */
interface SectionDraft { id: number; name: string; price: string; rows: string; seats: string; aisles: string }
type OfferKind = "early" | "group" | "coupon";
interface OfferDraft {
  id: number; kind: OfferKind; percent: string; except: string[];
  ends: string; seats: string; code: string; subtotal: string; cap: string;
}
interface TierDraft { id: number; hours: string; percent: string }

const OFFERS: Record<OfferKind, string> = { early: "Early bird", group: "Group discount", coupon: "Coupon" };
let nextId = 1;
const newSection = (): SectionDraft => ({ id: nextId++, name: "", price: "", rows: "", seats: "", aisles: "" });

export function NewEventPage() {
  const [defaults, setDefaults] = useState<{ value: EventDefaults | null } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [turn, setTurn] = useState(0);
  useEffect(() => {
    api<{ defaults: EventDefaults | null }>("/api/organizer/event-defaults")
      .then((d) => { setError(null); setDefaults({ value: d.defaults }); })
      .catch((e: unknown) => setError(messageOf(e)));
  }, [turn]);
  if (error) return <Failed message={error} retry={() => setTurn(turn + 1)} />;
  if (!defaults) return <Loading what="your settings" />;
  return (
    <div className="page">
      <h1>Add an event</h1>
      <p className="lead">It goes on sale as soon as you add it.</p>
      <EventForm start={defaults.value} />
    </div>
  );
}

function Field({ label, note, children, wide }: { label: string; note?: string; children: ReactNode; wide?: boolean }) {
  return <label className={wide ? "wide" : ""}>{label}{note && <span className="note"> {note}</span>}{children}</label>;
}

function EventForm({ start }: { start: EventDefaults | null }) {
  const navigate = useNavigate();
  const [name, setName] = useState("");
  const [venue, setVenue] = useState("");
  const [startsAt, setStartsAt] = useState("");
  const [zone, setZone] = useState(start?.timezone ?? Intl.DateTimeFormat().resolvedOptions().timeZone);
  const [sections, setSections] = useState<SectionDraft[]>(() => [newSection()]);
  const [offers, setOffers] = useState<OfferDraft[]>([]);
  const [tiers, setTiers] = useState<TierDraft[]>(() =>
    (start?.refund_tiers ?? []).map((t) => ({ id: nextId++, hours: String(t.hours_before), percent: String(t.percent) })));
  const [rules, setRules] = useState({
    maxSeats: String(start?.limits.max_seats_per_booking ?? ""),
    holdMinutes: String(start ? start.limits.hold_seconds / 60 : ""),
    holdsPerMinute: String(start?.limits.holds_per_minute ?? ""),
    fee: String(start?.charges.service_fee_percent ?? ""),
    feeMin: String(start?.charges.service_fee_min ?? ""),
    feeMax: String(start?.charges.service_fee_max ?? ""),
    vat: String(start?.charges.vat_percent ?? ""),
  });
  const [problems, setProblems] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const problemBox = useRef<HTMLDivElement>(null);
  useEffect(() => { if (problems.length) problemBox.current?.focus(); }, [problems]);

  const size = (text: string, most: number) => Math.max(0, Math.min(most, Math.floor(Number(text)) || 0));
  let before = 0;
  const planned = sections.map((s) => {
    const rows = rowNames(size(s.rows, 200), before);
    before += rows.length;
    return { ...s, rowNames: rows, perRow: size(s.seats, 100) };
  });
  const plan = planned.map((s) => (s.perRow ? s.rowNames.map(() => s.perRow) : []));
  const seats = plan.flat().reduce((sum, n) => sum + n, 0);
  const full = planned.reduce((sum, s) => sum + s.rowNames.length * s.perRow * (Number(s.price) || 0), 0);

  const change = <T extends { id: number }>(set: (f: (old: T[]) => T[]) => void, id: number, part: Partial<T>) =>
    set((old) => old.map((x) => (x.id === id ? { ...x, ...part } : x)));
  const remove = <T extends { id: number }>(set: (f: (old: T[]) => T[]) => void, id: number) =>
    set((old) => old.filter((x) => x.id !== id));
  const rule = (key: keyof typeof rules) => ({
    value: rules[key], onChange: (e: { target: { value: string } }) => setRules({ ...rules, [key]: e.target.value }),
  });

  async function submit(e: SyntheticEvent) {
    e.preventDefault();
    setBusy(true);
    setProblems([]);
    const body = {
      name, venue, starts_at: startsAt, timezone: zone,
      limits: {
        max_seats_per_booking: rules.maxSeats,
        hold_seconds: Math.round(Number(rules.holdMinutes) * 60),
        holds_per_minute: rules.holdsPerMinute,
      },
      charges: {
        service_fee_percent: rules.fee, service_fee_min: rules.feeMin,
        service_fee_max: rules.feeMax, vat_percent: rules.vat,
      },
      sections: planned.map((s) => ({
        name: s.name, price: s.price, rows: s.rowNames, seats_per_row: s.seats,
        aisles_after: s.aisles.split(/[\s,]+/).filter(Boolean),
      })),
      promotions: offers.map((o) => ({
        label: o.kind === "coupon" ? `Coupon ${o.code.toUpperCase()}` : OFFERS[o.kind],
        scope: o.kind === "early" ? "seat" : "booking",
        percent: o.percent,
        ...(o.kind === "early" && o.except.length ? { sections: sections.map((s) => s.name).filter((n) => !o.except.includes(n)) } : {}),
        ...(o.kind === "group" ? { min_seats: o.seats } : {}),
        ...(o.kind === "coupon" ? { coupon_code: o.code, min_subtotal: o.subtotal || 0, max_discount: o.cap || null } : {}),
        ends_at: o.ends || null,
      })),
      refund_tiers: tiers.map((t) => ({ hours_before: t.hours, percent: t.percent })),
    };
    try {
      const event = await api<EventSummary>("/api/organizer/events", { body });
      await navigate(`/?event=${event.id}`);
    } catch (e) {
      setProblems(e instanceof ApiError && e.violations.length ? e.violations.map((v) => v.message) : [messageOf(e)]);
      setBusy(false);
    }
  }

  return (
    <form className="new-event" onSubmit={(e) => void submit(e)}>
      <div className="form">
        {problems.length > 0 && (
          <div className="problems" role="alert" tabIndex={-1} ref={problemBox}>
            <strong>The event was not added yet</strong>
            <ul>{problems.map((p) => <li key={p}>{p}</li>)}</ul>
          </div>
        )}

        <fieldset>
          <legend>The event</legend>
          <div className="pair basics">
            <Field label="Name" wide><input required maxLength={200} value={name} onChange={(e) => setName(e.target.value)} /></Field>
            <Field label="Venue" wide><input maxLength={200} value={venue} onChange={(e) => setVenue(e.target.value)} /></Field>
            <Field label="Starts"><input type="datetime-local" required value={startsAt} onChange={(e) => setStartsAt(e.target.value)} /></Field>
            <Field label="Time zone">
              <input required list="zones" value={zone} onChange={(e) => setZone(e.target.value)} />
            </Field>
            <datalist id="zones">{Intl.supportedValuesOf("timeZone").map((z) => <option key={z} value={z} />)}</datalist>
          </div>
        </fieldset>

        <fieldset>
          <legend>Sections, from the stage back</legend>
          {planned.map((s, i) => (
            <div className="part" key={s.id} role="group" aria-label={`Section ${i + 1}`}>
              <header>
                <h3>{s.name || `Section ${i + 1}`}</h3>
                {sections.length > 1 && <button type="button" className="button small" aria-label={`Remove ${s.name || `section ${i + 1}`}`} onClick={() => remove(setSections, s.id)}>Remove</button>}
              </header>
              <div className="pair">
                <Field label="Section name"><input required maxLength={60} value={s.name} onChange={(e) => change(setSections, s.id, { name: e.target.value })} /></Field>
                <Field label="Price, BDT"><input required inputMode="decimal" value={s.price} onChange={(e) => change(setSections, s.id, { price: e.target.value })} /></Field>
                <Field label="Rows"><input required type="number" min={1} max={200} value={s.rows} onChange={(e) => change(setSections, s.id, { rows: e.target.value })} /></Field>
                <Field label="Seats per row"><input required type="number" min={1} max={100} value={s.seats} onChange={(e) => change(setSections, s.id, { seats: e.target.value })} /></Field>
                <Field label="Aisles" note="after seat, for example 4, 12. Leave empty for none." wide>
                  <input inputMode="numeric" value={s.aisles} onChange={(e) => change(setSections, s.id, { aisles: e.target.value })} />
                </Field>
              </div>
              {s.rowNames.length > 0 && <p className="note">{s.rowNames.length > 1 ? `Rows ${s.rowNames[0]} to ${s.rowNames.at(-1)}` : `Row ${s.rowNames[0]}`}</p>}
            </div>
          ))}
          <div className="actions"><button type="button" className="button" onClick={() => setSections([...sections, newSection()])}>Add a section</button></div>
        </fieldset>

        <fieldset>
          <legend>Offers, if you want any</legend>
          {offers.map((o) => (
            <div className="part" key={o.id} role="group" aria-label={OFFERS[o.kind]}>
              <header><h3>{OFFERS[o.kind]}</h3><button type="button" className="button small" aria-label={`Remove ${OFFERS[o.kind]}`} onClick={() => remove(setOffers, o.id)}>Remove</button></header>
              <div className="pair">
                {o.kind === "coupon" && <Field label="Code"><input required maxLength={40} autoCapitalize="characters" value={o.code} onChange={(e) => change(setOffers, o.id, { code: e.target.value })} /></Field>}
                <Field label="Discount, %"><input required inputMode="decimal" value={o.percent} onChange={(e) => change(setOffers, o.id, { percent: e.target.value })} /></Field>
                {o.kind === "group" && <Field label="From how many seats"><input required type="number" min={2} value={o.seats} onChange={(e) => change(setOffers, o.id, { seats: e.target.value })} /></Field>}
                {o.kind === "coupon" && <>
                  <Field label="Lowest subtotal, BDT"><input inputMode="decimal" value={o.subtotal} onChange={(e) => change(setOffers, o.id, { subtotal: e.target.value })} /></Field>
                  <Field label="Highest discount, BDT"><input inputMode="decimal" value={o.cap} onChange={(e) => change(setOffers, o.id, { cap: e.target.value })} /></Field>
                </>}
                <Field label="Ends" note="(empty: never)" wide><input type="datetime-local" value={o.ends} onChange={(e) => change(setOffers, o.id, { ends: e.target.value })} /></Field>
              </div>
              {o.kind === "early" && sections.filter((s) => s.name).length > 1 && (
                <div className="ticks" role="group" aria-label="Sections with this offer">
                  {sections.filter((s) => s.name).map((s) => (
                    <label key={s.id}>
                      <input type="checkbox" checked={!o.except.includes(s.name)}
                        disabled={!o.except.includes(s.name) && o.except.length >= sections.length - 1}
                        onChange={(e) => change(setOffers, o.id, { except: e.target.checked ? o.except.filter((n) => n !== s.name) : [...o.except, s.name] })} />
                      {s.name}
                    </label>
                  ))}
                </div>
              )}
            </div>
          ))}
          <div className="actions">
            {(Object.keys(OFFERS) as OfferKind[]).map((kind) => (
              <button key={kind} type="button" className="button small"
                onClick={() => setOffers([...offers, { id: nextId++, kind, percent: "", except: [], ends: "", seats: "", code: "", subtotal: "", cap: "" }])}>
                Add {OFFERS[kind].toLowerCase()}
              </button>
            ))}
          </div>
          <p className="note">A booking gets its early bird price plus the best one of group discount and coupon.</p>
        </fieldset>

        <details open={!start}>
          <summary>Fees, limits and refunds</summary>
          {start && <p className="note">Copied from your latest event.</p>}
          <div className="pair">
            <Field label="Service fee, %"><input required inputMode="decimal" {...rule("fee")} /></Field>
            <Field label="VAT, %"><input required inputMode="decimal" {...rule("vat")} /></Field>
            <Field label="Lowest fee, BDT"><input required inputMode="decimal" {...rule("feeMin")} /></Field>
            <Field label="Highest fee, BDT"><input required inputMode="decimal" {...rule("feeMax")} /></Field>
            <Field label="Seats per booking"><input required type="number" min={1} {...rule("maxSeats")} /></Field>
            <Field label="Minutes to pay"><input required type="number" min={1} max={60} step="any" {...rule("holdMinutes")} /></Field>
            <Field label="Holds per minute" note="for one account"><input required type="number" min={1} {...rule("holdsPerMinute")} /></Field>
          </div>
          {tiers.map((t) => (
            <div className="pair" key={t.id} role="group" aria-label="Refund rule">
              <Field label="Refund, %"><input required inputMode="decimal" value={t.percent} onChange={(e) => change(setTiers, t.id, { percent: e.target.value })} /></Field>
              <Field label="Hours before the start"><input required type="number" min={0} value={t.hours} onChange={(e) => change(setTiers, t.id, { hours: e.target.value })} /></Field>
              <div className="wide"><button type="button" className="button small" onClick={() => remove(setTiers, t.id)}>Remove this refund rule</button></div>
            </div>
          ))}
          <div className="actions"><button type="button" className="button small" onClick={() => setTiers([...tiers, { id: nextId++, hours: "", percent: "" }])}>Add a refund rule</button></div>
          <p className="note">Later than the last rule, a cancelled seat gets nothing back.</p>
        </details>

        <div className="actions"><button className="button primary" disabled={busy}>{busy ? "Adding the event" : "Add event"}</button></div>
      </div>

      <div className="preview" aria-live="polite">
        <HousePlan plan={plan} />
        <p>{seats ? <><strong>{plural(seats, "seat")}</strong>, BDT {full.toLocaleString("en-US")} if sold out at full price</> : "Your seating plan appears here."}</p>
      </div>
    </form>
  );
}
