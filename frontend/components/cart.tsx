"use client";

import {
  ArrowRight,
  Clock3,
  Minus,
  PackageCheck,
  Plus,
  ShieldCheck,
  ShoppingBag,
  Trash2,
  Wallet,
} from "lucide-react";
import { type FormEvent, useEffect, useState } from "react";
import {
  type Cart,
  type CartControl,
  label,
  money,
  type Pending,
  type Profile,
} from "../lib/types";
import { DietBadge } from "./catalog";
import { Empty, Modal } from "./ui";

export function CartPanel({
  cart,
  profile,
  restaurant,
  busy,
  control,
  close,
}: {
  cart: Cart | null;
  profile: Profile | null;
  restaurant?: string;
  busy: boolean;
  control: (command: CartControl) => void;
  close?: () => void;
}) {
  const [dialog, setDialog] = useState<"clear" | "budget" | null>(null);
  const limit =
    cart?.constraints.effective_max_total_paise ??
    (profile?.budget != null ? profile.budget * 100 : null);
  const total = cart?.total_paise ?? 0;
  const subtotal = cart?.items.reduce((amount, line) => amount + line.quantity, 0) ?? 0;
  return (
    <div className="cart-content">
      {!close && (
        <div className="cart-heading">
          <span className="empty-icon">
            <ShoppingBag size={19} />
          </span>
          <div>
            <h2>Your cart</h2>
            <p className="muted small">
              {subtotal} {subtotal === 1 ? "item" : "items"}
              {restaurant ? ` · ${restaurant}` : ""}
            </p>
          </div>
        </div>
      )}
      {cart?.items.length ? (
        <>
          {close && restaurant && <p className="muted">{restaurant}</p>}
          <ul className="cart-lines">
            {cart.items.map((line) => (
              <li key={line.dish.id}>
                <div className="cart-line-name">
                  <DietBadge dish={line.dish} />
                  <strong>{line.dish.name}</strong>
                  <span className="muted small">{money(line.dish.unit_price_paise)} each</span>
                </div>
                <div className="cart-line-controls">
                  <div className="quantity">
                    <button
                      disabled={busy || line.quantity === 1}
                      type="button"
                      aria-label={`Decrease ${line.dish.name} quantity`}
                      onClick={() =>
                        control({
                          operation: "quantity",
                          dish_id: line.dish.id,
                          quantity: line.quantity - 1,
                        })
                      }
                    >
                      <Minus size={15} />
                    </button>
                    <output aria-label="Quantity">{line.quantity}</output>
                    <button
                      disabled={busy || line.quantity === 99}
                      type="button"
                      aria-label={`Increase ${line.dish.name} quantity`}
                      onClick={() =>
                        control({
                          operation: "quantity",
                          dish_id: line.dish.id,
                          quantity: line.quantity + 1,
                        })
                      }
                    >
                      <Plus size={15} />
                    </button>
                  </div>
                  <strong>{money(line.line_total_paise)}</strong>
                  <button
                    className="icon-button"
                    type="button"
                    disabled={busy}
                    aria-label={`Remove ${line.dish.name}`}
                    onClick={() => control({ operation: "remove", dish_id: line.dish.id })}
                  >
                    <Trash2 size={16} />
                  </button>
                </div>
              </li>
            ))}
          </ul>
          <button
            className="button text-button small-button"
            type="button"
            disabled={busy}
            onClick={() => setDialog("clear")}
          >
            Clear cart
          </button>
          {cart.eta_minutes !== null && (
            <p className="eta">
              <Clock3 size={17} /> {cart.eta_minutes} min estimated delivery
            </p>
          )}
        </>
      ) : (
        <Empty icon={<ShoppingBag size={27} />} title="Your cart is empty">
          <p>Find something you like and add it here.</p>
        </Empty>
      )}
      {cart?.warnings.map((warning, index) => (
        // biome-ignore lint/suspicious/noArrayIndexKey: Warnings are static text in a single cart snapshot.
        <p key={`${warning.code}-${index}`} className="notice error-notice">
          {warning.message}
        </p>
      ))}
      <section className="budget-box" aria-label="Per-order budget">
        <div>
          <span>
            <Wallet size={16} /> Per-order budget
          </span>
          <strong>{limit !== null ? money(limit) : "No limit set"}</strong>
        </div>
        {limit !== null && (
          <>
            <progress
              max={Math.max(1, limit)}
              value={limit === 0 ? Number(total > 0) : Math.min(total, limit)}
              aria-label="Budget used"
            />
            <p className="muted small">
              {total > limit
                ? `${money(total - limit)} over this order's budget`
                : `${money(limit - total)} remaining for this order`}
            </p>
          </>
        )}
        {cart?.constraints.max_total_paise != null && (
          <p className="muted small">
            Cart limit {money(cart.constraints.max_total_paise)}
            {profile?.budget != null ? ` · Saved preference ${money(profile.budget * 100)}` : ""}
          </p>
        )}
        {cart?.constraints.diet && (
          <p className="muted small">Diet · {label(cart.constraints.diet)}</p>
        )}
        {!!cart?.constraints.exclude_allergens.length && (
          <p className="muted small">
            Avoid · {cart.constraints.exclude_allergens.map(label).join(", ")}
          </p>
        )}
        {cart?.constraints.max_eta_minutes && (
          <p className="muted small">ETA limit · {cart.constraints.max_eta_minutes} min</p>
        )}
        {(cart?.constraints.min_spice != null || cart?.constraints.max_spice != null) && (
          <p className="muted small">
            Spice · {cart?.constraints.min_spice ?? 0}–{cart?.constraints.max_spice ?? 5}/5
          </p>
        )}
        {limit !== null && (
          <button
            className="button text-button small-button"
            type="button"
            disabled={busy}
            onClick={() => setDialog("budget")}
          >
            Increase order budget
          </button>
        )}
      </section>
      <div className="cart-total">
        <div>
          <span>Total payable</span>
          <strong>{money(total)}</strong>
        </div>
        <button
          className="button primary full"
          type="button"
          disabled={busy || !cart?.items.length}
          onClick={() => {
            close?.();
            control({ operation: "review" });
          }}
        >
          Review order <ArrowRight size={17} />
        </button>
        <small>
          <ShieldCheck size={14} /> Review before you confirm
        </small>
      </div>
      {dialog === "clear" && (
        <Modal title="Clear your cart?" close={() => setDialog(null)}>
          <p>This removes all items and the constraints set for this cart.</p>
          <div className="action-row">
            <button type="button" className="button outline" onClick={() => setDialog(null)}>
              Keep cart
            </button>
            <button
              type="button"
              className="button primary"
              onClick={() => {
                setDialog(null);
                control({ operation: "clear" });
              }}
            >
              Clear cart
            </button>
          </div>
        </Modal>
      )}
      {dialog === "budget" && (
        <Modal title="Request a higher limit" close={() => setDialog(null)}>
          <form
            className="form-stack"
            onSubmit={(event: FormEvent<HTMLFormElement>) => {
              event.preventDefault();
              const rupees = Number(new FormData(event.currentTarget).get("limit"));
              setDialog(null);
              close?.();
              control({ operation: "budget", new_limit_paise: rupees * 100 });
            }}
          >
            <p>
              Current spending limit {limit !== null && money(limit)}. You’ll review the proposed
              amount before applying it.
            </p>
            <label>
              New limit (₹)
              <input
                name="limit"
                type="number"
                required
                min={Math.floor((limit ?? 0) / 100) + 1}
                max={1000000}
                step={1}
              />
            </label>
            <button className="button primary" type="submit">
              Review new limit
            </button>
          </form>
        </Modal>
      )}
    </div>
  );
}

export function ApprovalCard({
  action,
  restaurant,
  busy,
  decide,
  refresh,
}: {
  action: Pending;
  restaurant?: string;
  busy: boolean;
  decide: (decision: "approve" | "decline") => void;
  refresh: () => void;
}) {
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, []);
  const isBudget = action.stage === "budget";
  const second = action.stage === "high_value";
  const seconds = Math.max(0, Math.ceil((Date.parse(action.expires_at) - now) / 1000));
  if (action.stage === "switch_restaurant" && action.switch_candidate) {
    return (
      <section className="approval-card surface" aria-label="Restaurant switch confirmation">
        <h3>Switch restaurants?</h3>
        <p>
          Replace the items from {restaurant ?? "your current restaurant"} with{" "}
          {action.switch_quantity} × {action.switch_candidate.dish.name} from{" "}
          {action.switch_candidate.restaurant}?
        </p>
        {!seconds && (
          <p className="muted small">This confirmation expired. Select the dish again.</p>
        )}
        <div className="action-row">
          <button
            className="button outline"
            disabled={busy}
            type="button"
            onClick={() => decide("decline")}
          >
            Keep current cart
          </button>
          <button
            className="button primary"
            disabled={busy || !seconds}
            type="button"
            onClick={() => decide("approve")}
          >
            Replace cart
          </button>
        </div>
      </section>
    );
  }
  return (
    <section
      className="approval-card surface"
      aria-label={isBudget ? "Budget approval" : "Order preview"}
    >
      <div className="approval-title">
        <span className="empty-icon">
          {isBudget ? <Wallet size={19} /> : <PackageCheck size={19} />}
        </span>
        <div>
          <h3>
            {isBudget
              ? "Review spending limit"
              : second
                ? "Confirm high-value order"
                : "Review your order"}
          </h3>
          <p className="muted small">
            {isBudget ? "Applies to this cart" : (restaurant ?? "Order preview")}
          </p>
        </div>
      </div>
      {second && (
        <p className="notice">
          Your total is {money(action.total_paise)}. Orders above ₹2,000 require a separate
          confirmation.
        </p>
      )}
      {isBudget ? (
        <div className="approval-line">
          <span>
            Current limit{" "}
            <strong>{money(action.cart.constraints.effective_max_total_paise ?? 0)}</strong>
          </span>
          <strong>Proposed {money(action.total_paise)}</strong>
        </div>
      ) : (
        <>
          <ul className="approval-lines">
            {action.cart.items.map((line) => (
              <li key={line.dish.id}>
                <div>
                  <strong>
                    {line.quantity} × {line.dish.name}
                  </strong>
                  <p className="muted small">
                    {money(line.dish.unit_price_paise)} each ·{" "}
                    {line.dish.allergens?.length
                      ? line.dish.allergens.map(label).join(", ")
                      : "No allergens listed"}
                  </p>
                  <DietBadge dish={line.dish} />
                </div>
                <strong>{money(line.line_total_paise)}</strong>
              </li>
            ))}
          </ul>
          <div className="approval-line">
            <span>
              {action.cart.eta_minutes
                ? `${action.cart.eta_minutes} min estimated`
                : "Estimated delivery unavailable"}
            </span>
            <strong>{money(action.total_paise)}</strong>
          </div>
        </>
      )}
      {action.cart.warnings.map((warning, index) => (
        // biome-ignore lint/suspicious/noArrayIndexKey: Warnings are static text in a single preview.
        <p className="notice error-notice" key={`${warning.code}-${index}`}>
          {warning.message}
        </p>
      ))}
      <p className="muted small">
        {seconds
          ? `Expires in ${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`
          : "This approval expired."}
      </p>
      <div className="action-row">
        <button
          className="button outline"
          disabled={busy}
          type="button"
          onClick={() => decide("decline")}
        >
          Decline
        </button>
        {seconds > 0 ? (
          <button
            className="button primary"
            type="button"
            disabled={busy}
            onClick={() => decide("approve")}
          >
            {isBudget
              ? "Approve new limit"
              : second
                ? "Confirm high-value order"
                : action.requires_extra_confirmation
                  ? "Approve preview"
                  : "Confirm order"}
          </button>
        ) : (
          !isBudget && (
            <button className="button primary" type="button" disabled={busy} onClick={refresh}>
              Refresh preview
            </button>
          )
        )}
      </div>
    </section>
  );
}
