"use client";

import { ArrowRight, CircleCheck, Leaf, MapPin } from "lucide-react";
import { useRouter } from "next/navigation";
import { type FormEvent, useEffect, useState } from "react";
import { errorText, jsonBody } from "../lib/http";
import { allergens, cities, diets, label, money, type Profile } from "../lib/types";
import { useSession } from "./auth";
import { PageShell } from "./page-shell";
import { useToast } from "./toasts";
import { ErrorNotice } from "./ui";

type Favorite = { key: string; name: string; orders: number };
type Learned = {
  enabled: boolean;
  completed_orders: number;
  dishes: Favorite[];
  cuisines: Favorite[];
  restaurants: Favorite[];
  typical_spend_paise: [number, number] | null;
  spice_level: number | null;
};

function OrderPreferences() {
  const { get } = useSession();
  const [memory, setMemory] = useState<Learned | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    get<Learned>("profile/personalization", { signal: controller.signal })
      .then(setMemory)
      .catch((reason) => {
        if (!controller.signal.aborted) setError(errorText(reason));
      });
    return () => controller.abort();
  }, [get]);

  async function change(reset: boolean) {
    if (!memory) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const result = reset
        ? await get<Learned>("profile/personalization/reset", { method: "POST" })
        : await get<Learned>(
            "profile/personalization",
            jsonBody({ enabled: !memory.enabled }, "PATCH"),
          );
      setMemory(result);
      setNotice(
        reset
          ? "Learned preferences reset. Your order history is kept."
          : "Personalization setting saved.",
      );
    } catch (reason) {
      setError(errorText(reason));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="surface padded form-stack">
      <h2>Personalization from orders</h2>
      <p className="muted">
        Use completed orders to rank suggestions that fit your current request and restrictions.
      </p>
      {memory && (
        <>
          <label className="choice">
            <input
              type="checkbox"
              checked={memory.enabled}
              disabled={busy}
              onChange={() => void change(false)}
            />
            Use my order history
          </label>
          {memory.enabled &&
            (memory.completed_orders ? (
              <dl className="form-stack">
                {(
                  [
                    ["Frequent dishes", memory.dishes],
                    ["Cuisines", memory.cuisines],
                    ["Restaurants", memory.restaurants],
                  ] as const
                ).map(([title, favorites]) => (
                  <div key={title}>
                    <dt>
                      <strong>{title}</strong>
                    </dt>
                    <dd>{favorites.map((item) => `${item.name} (${item.orders})`).join(", ")}</dd>
                  </div>
                ))}
                {memory.typical_spend_paise && (
                  <div>
                    <dt>
                      <strong>Typical order spend</strong>
                    </dt>
                    <dd>{memory.typical_spend_paise.map(money).join(" – ")}</dd>
                  </div>
                )}
                {memory.spice_level !== null && (
                  <div>
                    <dt>
                      <strong>Most common spice level</strong>
                    </dt>
                    <dd>{memory.spice_level}/5</dd>
                  </div>
                )}
              </dl>
            ) : (
              <p>No learned preferences yet.</p>
            ))}
          <div>
            <button
              type="button"
              className="button outline"
              disabled={busy}
              onClick={() => void change(true)}
            >
              Reset learned preferences
            </button>
          </div>
        </>
      )}
      {notice && <p role="status">{notice}</p>}
      <ErrorNotice>{error}</ErrorNotice>
    </section>
  );
}

export function Preferences({ onboarding = false }: { onboarding?: boolean }) {
  const { get } = useSession();
  const router = useRouter();
  const notify = useToast();
  const [profile, setProfile] = useState<Profile | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState(false);
  const [retry, setRetry] = useState(0);
  // biome-ignore lint/correctness/useExhaustiveDependencies: Explicit retries rerun the preference read.
  useEffect(() => {
    const controller = new AbortController();
    get<Profile>("profile", { signal: controller.signal })
      .then(setProfile)
      .catch((reason) => {
        if (!controller.signal.aborted) setError(errorText(reason));
      });
    return () => controller.abort();
  }, [get, retry]);
  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const lat = String(form.get("lat") || "");
    const lng = String(form.get("lng") || "");
    if (Boolean(lat) !== Boolean(lng)) {
      setError("Enter both coordinates, or leave both blank.");
      return;
    }
    const budget = String(form.get("budget") || "");
    setError("");
    setSaved(false);
    setBusy(true);
    try {
      const updated = await get<Profile>(
        "profile",
        jsonBody(
          {
            city: form.get("city"),
            address: String(form.get("address") || "").trim() || null,
            diet: form.get("diet") || null,
            allergens: form.getAll("allergens"),
            budget: budget ? Number(budget) : null,
            lat: lat ? Number(lat) : null,
            lng: lng ? Number(lng) : null,
          },
          "PATCH",
        ),
      );
      setProfile(updated);
      setSaved(true);
      notify("Preferences saved.");
      if (onboarding) router.replace("/genie");
    } catch (reason) {
      setError(errorText(reason));
      notify(errorText(reason), true);
    } finally {
      setBusy(false);
    }
  }
  return (
    <PageShell>
      <div className="form-page">
        <div className="page-heading">
          <div className="kicker">
            <Leaf size={16} /> FOOD PREFERENCES
          </div>
          <h1>{onboarding ? "Make it yours." : "Your preferences"}</h1>
          <p>
            {onboarding
              ? "Tell Genie what works for you before you order."
              : "Manage the delivery and food preferences Genie uses."}
          </p>
        </div>
        {!profile ? (
          <div className="surface padded">
            {error ? (
              <>
                <ErrorNotice>{error}</ErrorNotice>
                <button
                  type="button"
                  className="button outline"
                  onClick={() => {
                    setError("");
                    setRetry(retry + 1);
                  }}
                >
                  Try again
                </button>
              </>
            ) : (
              <p role="status">Loading preferences…</p>
            )}
          </div>
        ) : (
          <form className="form-stack" onSubmit={save}>
            <section className="surface padded form-stack">
              <h2>
                <MapPin size={19} /> Delivery location
              </h2>
              <div className="field-grid">
                <label>
                  City
                  <select name="city" defaultValue={profile.city ?? ""} required>
                    <option value="">Choose a city</option>
                    {cities.map((city) => (
                      <option key={city}>{city}</option>
                    ))}
                  </select>
                </label>
                <label>
                  Default per-order budget (₹)
                  <input
                    name="budget"
                    type="number"
                    min={0}
                    max={1000000}
                    step={1}
                    defaultValue={profile.budget ?? ""}
                  />
                </label>
              </div>
              <label>
                Address <small>Optional</small>
                <input
                  name="address"
                  autoComplete="street-address"
                  defaultValue={profile.address ?? ""}
                  maxLength={500}
                />
              </label>
              <details>
                <summary>Optional delivery coordinates</summary>
                <div className="field-grid">
                  <label>
                    Latitude
                    <input
                      name="lat"
                      type="number"
                      min={-90}
                      max={90}
                      step="any"
                      defaultValue={profile.lat ?? ""}
                    />
                  </label>
                  <label>
                    Longitude
                    <input
                      name="lng"
                      type="number"
                      min={-180}
                      max={180}
                      step="any"
                      defaultValue={profile.lng ?? ""}
                    />
                  </label>
                </div>
              </details>
            </section>
            <section className="surface padded form-stack">
              <h2>
                <Leaf size={19} /> Diet and allergens
              </h2>
              <label>
                Dietary preference
                <select name="diet" defaultValue={profile.diet ?? ""} required>
                  <option value="">Choose a diet</option>
                  {Object.entries(diets).map(([id, name]) => (
                    <option key={id} value={id}>
                      {name}
                    </option>
                  ))}
                </select>
              </label>
              <fieldset>
                <legend>Allergens to avoid</legend>
                <div className="choice-grid">
                  {allergens.map((allergen) => (
                    <label key={allergen} className="choice">
                      <input
                        type="checkbox"
                        name="allergens"
                        value={allergen}
                        defaultChecked={profile.allergens.includes(allergen)}
                      />{" "}
                      {label(allergen)}
                    </label>
                  ))}
                </div>
              </fieldset>
              <p className="muted small">
                Allergen labels come from the supplied catalog. Cross-contact safety cannot be
                established from these labels.
              </p>
            </section>
            {!onboarding && (
              <p className="notice">
                Changing preferences can make cart items incompatible and invalidate a pending
                checkout preview.
              </p>
            )}
            <ErrorNotice>{error}</ErrorNotice>
            {saved && (
              <p role="status" className="notice success">
                <CircleCheck size={17} /> Preferences saved.
              </p>
            )}
            <button className="button primary" disabled={busy} type="submit">
              {busy ? "Saving…" : onboarding ? "Save and open Genie" : "Save preferences"}{" "}
              <ArrowRight size={17} />
            </button>
          </form>
        )}
        {!onboarding && profile && <OrderPreferences />}
      </div>
    </PageShell>
  );
}
