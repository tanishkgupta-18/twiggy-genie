"use client";

import { Clock3, Flame, Leaf, Plus, Star, Utensils } from "lucide-react";
import { type Dish, label, money, type Restaurant } from "../lib/types";

export function DietBadge({ dish }: { dish: Dish }) {
  return (
    <span className={`tag diet-${dish.veg_type}`}>
      <Leaf size={13} />
      {dish.veg_type === "veg" ? "Veg" : dish.veg_type === "egg" ? "Egg" : "Non-veg"}
    </span>
  );
}

export function DishCard({
  dish,
  restaurant,
  reason,
  add,
  disabled,
}: {
  dish: Dish;
  restaurant: string;
  reason?: string | null;
  add: (id: string) => void;
  disabled?: boolean;
}) {
  return (
    <article className="dish-card">
      <div className="dish-main">
        <div className="dish-label">
          <DietBadge dish={dish} />
          {dish.jain_friendly && <span className="tag">Jain-friendly</span>}
        </div>
        <h3>{dish.name}</h3>
        <p className="muted small">{restaurant}</p>
        {reason && <p className="small">{reason}</p>}
        <div className="dish-meta">
          <span>
            <Star size={14} /> {dish.rating.toFixed(1)}
          </span>
          {dish.eta_minutes !== null && (
            <span>
              <Clock3 size={14} /> {dish.eta_minutes} min
            </span>
          )}
          <span>
            <Flame size={14} /> Spice {dish.spice_level}/5
          </span>
        </div>
        <p className="small muted">
          {dish.allergens === null
            ? "Allergen labels unavailable"
            : dish.allergens.length
              ? `Listed allergens · ${dish.allergens.map(label).join(", ")}`
              : "No allergens listed"}
        </p>
      </div>
      <div className="dish-foot">
        <strong>{money(dish.unit_price_paise)}</strong>
        <button
          type="button"
          className="button outline small-button"
          onClick={() => add(dish.id)}
          disabled={disabled}
          aria-label={`Add ${dish.name}`}
        >
          <Plus size={16} /> Add
        </button>
      </div>
    </article>
  );
}

export function RestaurantInfo({ restaurant, eta }: { restaurant: Restaurant; eta?: number }) {
  return (
    <div className="restaurant-info">
      <span className="empty-icon">
        <Utensils size={20} />
      </span>
      <div>
        <h2>{restaurant.name}</h2>
        <p className="muted">
          {restaurant.cuisine} · {restaurant.city}
        </p>
      </div>
      <div className="restaurant-meta">
        <span className="tag">
          <Star size={14} /> {restaurant.rating.toFixed(1)}
        </span>
        {eta !== undefined && (
          <span className="tag">
            <Clock3 size={14} /> From {eta} min
          </span>
        )}
        <span className={`tag ${restaurant.is_open ? "diet-veg" : "diet-nonveg"}`}>
          {restaurant.is_open ? "Open" : "Closed"}
        </span>
      </div>
    </div>
  );
}
