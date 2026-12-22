"use client";

import { Compass, Search as SearchIcon, Utensils } from "lucide-react";
import Link from "next/link";
import { type FormEvent, useEffect, useRef, useState } from "react";
import { errorText } from "../lib/http";
import { type CartControl, diets, type Match, type Menu, type Search } from "../lib/types";
import { useOrdering } from "../lib/use-ordering";
import { useSession } from "./auth";
import { useCartSwitch } from "./cart-switch";
import { DishCard, RestaurantInfo } from "./catalog";
import { PageShell } from "./page-shell";
import { Empty, ErrorNotice, Modal } from "./ui";

const cuisines = [
  "Biryani",
  "Chinese",
  "Desserts",
  "Healthy",
  "North Indian",
  "Seafood",
  "South Indian",
  "Street Food",
];

export function Explore() {
  const { get } = useSession();
  const ordering = useOrdering();
  const [filters, setFilters] = useState("limit=6");
  const [results, setResults] = useState<Match[]>([]);
  const [cursor, setCursor] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [changed, setChanged] = useState(false);
  const [menu, setMenu] = useState<Menu | null>(null);
  const [menuError, setMenuError] = useState("");
  const [menuOpen, setMenuOpen] = useState(false);
  const menuRequest = useRef<AbortController | null>(null);
  const query = useRef<AbortController | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    query.current = controller;
    setLoading(true);
    setError("");
    get<Search>(`restaurants?${filters}`, { signal: controller.signal })
      .then((data) => {
        if (!controller.signal.aborted) {
          setResults(data.restaurants);
          setCursor(data.next_cursor);
        }
      })
      .catch((reason) => {
        if (!controller.signal.aborted) {
          setResults([]);
          setError(errorText(reason));
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => {
      controller.abort();
      query.current?.abort();
      menuRequest.current?.abort();
    };
  }, [get, filters]);

  function search(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const args = new URLSearchParams("limit=6");
    for (const [name, value] of new FormData(event.currentTarget)) {
      const text = String(value).trim();
      if (text) args.set(name, text);
    }
    setFilters(args.toString());
  }

  async function next() {
    if (!cursor || loading) return;
    const controller = new AbortController();
    query.current?.abort();
    query.current = controller;
    setLoading(true);
    setError("");
    try {
      const data = await get<Search>(
        `restaurants?${filters}&cursor=${encodeURIComponent(cursor)}`,
        { signal: controller.signal },
      );
      if (!controller.signal.aborted) {
        setResults((previous) => [...previous, ...data.restaurants]);
        setCursor(data.next_cursor);
      }
    } catch (reason) {
      if (!controller.signal.aborted) setError(errorText(reason));
    } finally {
      if (!controller.signal.aborted) setLoading(false);
    }
  }

  async function openMenu(id: string, previous?: Menu) {
    menuRequest.current?.abort();
    const controller = new AbortController();
    menuRequest.current = controller;
    setMenuOpen(true);
    setMenu(previous ?? null);
    setMenuError("");
    const args = new URLSearchParams(filters);
    for (const name of ["query", "cuisine", "min_rating", "open_only"]) args.delete(name);
    args.set("limit", "15");
    if (previous?.next_cursor) args.set("cursor", previous.next_cursor);
    try {
      const data = await get<Menu>(`restaurants/${id}/menu?${args}`, { signal: controller.signal });
      if (!controller.signal.aborted)
        setMenu(previous ? { ...data, dishes: [...previous.dishes, ...data.dishes] } : data);
    } catch (cause) {
      if (!controller.signal.aborted) setMenuError(errorText(cause));
    }
  }

  function submit(command: CartControl) {
    setChanged(false);
    void ordering.submit({ control: command }).then(setChanged);
  }
  const cartSwitch = useCartSwitch(ordering.cart, submit);
  const frozen = ordering.busy || ordering.loading;
  return (
    <PageShell>
      <div className="page-heading">
        <div className="kicker">
          <Compass size={16} /> RESTAURANTS & DISHES
        </div>
        <h1>Explore the catalog</h1>
        <p>Find available food in your delivery city using your saved preferences.</p>
      </div>
      <form className="surface padded explore-form" onSubmit={search}>
        <div className="search-box">
          <label>
            Search <input name="query" placeholder="Dish or restaurant" maxLength={120} />
          </label>
          <button className="button primary" type="submit">
            <SearchIcon size={17} /> Search
          </button>
        </div>
        <div className="filter-grid">
          <label>
            Cuisine
            <select name="cuisine">
              <option value="">Any cuisine</option>
              {cuisines.map((name) => (
                <option key={name}>{name}</option>
              ))}
            </select>
          </label>
          <label>
            Diet
            <select name="diet">
              <option value="">Saved preference</option>
              {Object.entries(diets).map(([id, name]) => (
                <option key={id} value={id}>
                  {name}
                </option>
              ))}
            </select>
          </label>
          <label>
            Max price (₹)
            <input name="max_price" type="number" min={0} max={1000000} />
          </label>
          <label>
            Min. rating
            <input name="min_rating" type="number" min={0} max={5} step={0.1} />
          </label>
          <label>
            Max. spice
            <select name="max_spice">
              <option value="">Any</option>
              {[0, 1, 2, 3, 4, 5].map((n) => (
                <option key={n}>{n}</option>
              ))}
            </select>
          </label>
          <label>
            Max ETA (min)
            <input name="max_eta_minutes" type="number" min={1} max={100000} />
          </label>
          <label>
            Availability
            <select name="open_only">
              <option value="true">Open only</option>
              <option value="false">Include closed</option>
            </select>
          </label>
        </div>
      </form>
      <ErrorNotice>{error || ordering.error}</ErrorNotice>
      {changed && (
        <p role="status" className="notice success">
          Cart updated.{" "}
          <Link
            href={
              ordering.conversation ? `/genie?conversation=${ordering.conversation.id}` : "/genie"
            }
          >
            View your cart
          </Link>
        </p>
      )}
      {ordering.busy && (
        <p role="status" className="notice">
          {ordering.phase}
        </p>
      )}
      {loading && !results.length && (
        <p role="status" className="loading-card">
          Finding restaurants…
        </p>
      )}
      {!loading && !error && !results.length && (
        <Empty icon={<Utensils size={27} />} title="No matching restaurants">
          <p>Try a different search or change the discovery filters.</p>
        </Empty>
      )}
      <div className="explore-results">
        {results.map((item) => (
          <section key={item.id} className="surface padded">
            <RestaurantInfo restaurant={item} eta={item.min_eta_minutes} />
            <div className="dish-grid">
              {item.eligible_dishes.slice(0, 3).map((dish) => (
                <DishCard
                  key={dish.id}
                  dish={dish}
                  restaurant={item.name}
                  add={() => cartSwitch.add({ restaurant: item.name, dish })}
                  disabled={!item.is_open || frozen}
                />
              ))}
            </div>
            <button className="button outline" type="button" onClick={() => void openMenu(item.id)}>
              Browse menu
            </button>
          </section>
        ))}
      </div>
      {cursor && (
        <button type="button" disabled={loading} className="button outline" onClick={next}>
          {loading ? "Loading…" : "More restaurants"}
        </button>
      )}
      {menuOpen && (
        <Modal
          title={menu?.restaurant.name ?? "Restaurant menu"}
          close={() => {
            menuRequest.current?.abort();
            setMenuOpen(false);
          }}
        >
          <ErrorNotice>{menuError || ordering.error}</ErrorNotice>
          {changed && (
            <p role="status" className="notice success">
              Cart updated.
            </p>
          )}
          {!menu && !menuError && <p role="status">Loading menu…</p>}
          {menu && (
            <>
              <RestaurantInfo restaurant={menu.restaurant} />
              {!menu.dishes.length && <p>No compatible dishes match those filters.</p>}
              <div className="dish-grid">
                {menu.dishes.map((dish) => (
                  <DishCard
                    key={dish.id}
                    dish={dish}
                    restaurant={menu.restaurant.name}
                    add={() => cartSwitch.add({ restaurant: menu.restaurant.name, dish })}
                    disabled={!menu.restaurant.is_open || frozen}
                  />
                ))}
              </div>
              {menu.next_cursor && (
                <button
                  type="button"
                  className="button outline"
                  onClick={() => void openMenu(menu.restaurant.id, menu)}
                >
                  More dishes
                </button>
              )}
            </>
          )}
        </Modal>
      )}
      {cartSwitch.dialog}
    </PageShell>
  );
}
