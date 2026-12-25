"use client";

import { useState } from "react";
import type { Cart, CartControl, Menu, Recommendation } from "../lib/types";
import { useSession } from "./auth";
import { Modal } from "./ui";

export function useCartSwitch(cart: Cart | null, submit: (control: CartControl) => void) {
  const { get } = useSession();
  const [choice, setChoice] = useState<{
    item: Recommendation;
    version: number;
    previous: string;
  } | null>(null);

  function add(item: Recommendation) {
    if (
      !cart?.items.length ||
      !cart.restaurant_id ||
      cart.restaurant_id === item.dish.restaurant_id
    ) {
      submit({ operation: "add", dish_id: item.dish.id });
      return;
    }
    const version = cart.version;
    setChoice({ item, version, previous: "the current restaurant" });
    void get<Menu>(`restaurants/${cart.restaurant_id}/menu?limit=1`)
      .then(({ restaurant }) => {
        setChoice((current) =>
          current?.version === version && current.item.dish.id === item.dish.id
            ? { ...current, previous: restaurant.name }
            : current,
        );
      })
      .catch(() => undefined);
  }

  const dialog = choice && (
    <Modal title="Switch restaurants?" close={() => setChoice(null)}>
      <p>
        Your cart has items from {choice.previous}. Replacing it will remove those items and add{" "}
        <strong>{choice.item.dish.name}</strong> from <strong>{choice.item.restaurant}</strong>.
      </p>
      <div className="action-row">
        <button type="button" className="button outline" onClick={() => setChoice(null)}>
          Keep current cart
        </button>
        <button
          type="button"
          className="button primary"
          onClick={() => {
            submit({
              operation: "switch_restaurant",
              dish_id: choice.item.dish.id,
              expected_cart_version: choice.version,
            });
            setChoice(null);
          }}
        >
          Replace cart
        </button>
      </div>
    </Modal>
  );
  return { add, dialog };
}
