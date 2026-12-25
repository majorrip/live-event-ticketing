import type { ReactNode } from "react";
import { bdtExact, countdown } from "../lib/format";
import type { Price } from "../lib/types";

export function Loading({ what }: { what: string }) {
  return (
    <div className="state" role="status">
      <span className="spinner" aria-hidden="true" />
      Loading {what}
    </div>
  );
}

export function Failed({ message, retry }: { message: string; retry?: () => void }) {
  return (
    <div className="state" role="alert">
      <p>{message}</p>
      {retry && <button className="button" onClick={retry}>Try again</button>}
    </div>
  );
}

export function Notice({ tone, title, children }: {
  tone: "info" | "warn" | "good";
  title?: string;
  children: ReactNode;
}) {
  return (
    <div className={`notice notice-${tone}`}>
      {title && <h2>{title}</h2>}
      {children}
    </div>
  );
}

export function Countdown({ left, total }: { left: number; total: number }) {
  const urgent = left <= 60_000;
  // Screen readers hear each full minute and the last 30 seconds, not every tick.
  const spoken = left <= 30_000 ? "Less than 30 seconds left" : `${Math.ceil(left / 60_000)} minutes left`;
  return (
    <div className={urgent ? "countdown urgent" : "countdown"}>
      <strong aria-hidden="true">{countdown(left)}</strong>
      <span aria-hidden="true">{urgent ? "Hurry, your seats are released soon" : "left to pay for these seats"}</span>
      <span className="sr" role="status">{spoken}</span>
      <div className="countdown-bar" aria-hidden="true">
        <div style={{ transform: `scaleX(${Math.max(0, Math.min(1, left / total))})` }} />
      </div>
    </div>
  );
}

const COUPON: Record<Price["coupon_result"], string> = {
  "": "",
  applied: "Coupon applied.",
  not_best: "Your coupon is valid, but this booking already gets a bigger discount.",
  below_minimum: "This coupon needs a higher subtotal than your seats have.",
  expired: "This coupon has ended.",
  unknown: "No such coupon for this event.",
};

export function couponMessage(price: Price): string {
  return COUPON[price.coupon_result];
}

export function Breakdown({ price }: { price: Price }) {
  const lines: [string, number][] = [
    ["Seats", price.gross],
    ["Early bird", -price.early_bird],
    [price.discount_label || "Discount", -price.discount],
    ["Service fee", price.service_fee],
    ["VAT", price.vat],
  ];
  return (
    <dl className="breakdown">
      {lines.map(([label, amount]) => (
        <div key={label}>
          <dt>{label}</dt>
          <dd>{bdtExact(amount)}</dd>
        </div>
      ))}
      <div className="payable">
        <dt>To pay</dt>
        <dd>BDT {bdtExact(price.payable).replace(".00", "")}</dd>
      </div>
    </dl>
  );
}
