/** Shapes of the API. Money is integer poisha; times are ISO strings. */

export type Role = "customer" | "organizer";
export interface User { email: string; name: string; role: Role }

export interface EventSummary {
  id: number;
  name: string;
  venue: string;
  starts_at: string;
  timezone: string;
}

export interface ListedEvent extends EventSummary {
  price_from: number | null;
  seats_left: number;
  /** Seats per row, for each section from the stage back. */
  plan: number[][];
}

export type SeatState = "free" | "held" | "sold";
export interface Seat {
  seat: string;
  number: number;
  position: number;
  state: SeatState;
  until: string | null;
}
export interface Section { name: string; price: number; rows: { label: string; seats: Seat[] }[] }
export interface MyHold { id: string; hold_expires_at: string; seats: string[] }
export interface SeatMapData {
  event: EventSummary;
  max_seats: number;
  hold_seconds: number;
  sales_open: boolean;
  seq: number;
  sections: Section[];
  my_hold: MyHold | null;
}

export interface SeatChange { seat: string; state: SeatState; until: string | null }
export interface NumberedChange { seq: number; changes: SeatChange[] }
export type CatchUp = { seq: number; changes: NumberedChange[] } | { seq: number; map: SeatMapData };

export interface Violation { rule: string; seats: string[]; message: string }
export interface Price {
  gross: number;
  early_bird: number;
  discount: number;
  discount_label: string;
  service_fee: number;
  vat: number;
  payable: number;
  coupon_result: "" | "applied" | "not_best" | "below_minimum" | "expired" | "unknown";
}
export interface Quote { price: Price | null; violations: Violation[] }

export interface BookingSeat {
  seat: string;
  section: string;
  list_price: number;
  early_bird: number;
  net_price: number;
  cancelled: boolean;
  ticket: string | null;
  refunded: number | null;
  refund_if_cancelled_now: number | null;
}
export interface Booking {
  id: string;
  reference: string;
  status: "HELD" | "PAID" | "EXPIRED" | "RELEASED" | "CANCELLED";
  event: EventSummary;
  created_at: string;
  hold_expires_at: string;
  paid_at: string | null;
  coupon: string;
  price: Price;
  seats: BookingSeat[];
  refund_percent_now: number;
  payment: {
    status: "PENDING" | "FAILED" | "SUCCEEDED" | "AMOUNT_MISMATCH" | "REFUND_DUE" | "REFUNDED";
    note: string;
    received_bdt: number | null;
  } | null;
}

export interface OrganizerEvent extends EventSummary {
  first_sale: string | null;
  last_sale: string | null;
  is_listed: boolean;
}
export interface EventDefaults {
  timezone: string;
  limits: { max_seats_per_booking: number; hold_seconds: number; holds_per_minute: number };
  charges: { service_fee_percent: number; service_fee_min: number; service_fee_max: number; vat_percent: number };
  refund_tiers: { hours_before: number; percent: number }[];
}
export interface Day { day: string; revenue: number; bookings: number; refunded: number }
export interface SectionReport {
  name: string;
  seats: number;
  sold: number;
  occupancy: string;
  seats_cancelled: number;
  refunds_paid: number;
}
export interface BookingPage {
  total: number;
  total_is_minimum: boolean;
  next: string | null;
  results: {
    id: string;
    reference: string;
    email: string;
    status: string;
    paid_at: string;
    payable: number;
    refunded: number;
    seats: { seat: string; cancelled: boolean }[];
  }[];
}
export interface Issue {
  id: number;
  ref: string;
  status: "AMOUNT_MISMATCH" | "REFUND_DUE";
  note: string;
  expected_bdt: number;
  received_bdt: number | null;
  settled_at: string | null;
  email: string;
  booking: string;
}
