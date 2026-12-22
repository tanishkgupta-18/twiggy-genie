"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useSession } from "../components/auth";
import { useToast } from "../components/toasts";
import { ApiError, errorText, jsonBody } from "./http";
import { readEvents } from "./sse";
import type {
  Activity,
  Cart,
  CartControl,
  Conversation,
  ConversationDetail,
  Message,
  Order,
  Pending,
  Profile,
  Recommendation,
  RestaurantRecommendation,
  TurnEvent,
} from "./types";

const wait = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms));
const mutationMessages: Record<string, string> = {
  "Add dish": "Dish added to your cart.",
  "Update quantity": "Quantity updated.",
  "Remove dish": "Dish removed from your cart.",
  "Replace dish": "Dish replaced.",
  "Replace cart restaurant": "Cart replaced.",
  "Clear cart": "Cart cleared.",
  "Apply approved cart budget": "Order budget updated.",
  "Place approved order": "Order placed.",
  "Cancel order": "Order cancelled.",
};

export function useOrdering(initial: string | null = null, keepUrl = false) {
  const { get, request } = useSession();
  const notify = useToast();
  const active = useRef<Conversation | null>(null);
  const work = useRef<AbortController | null>(null);
  const selected = useRef<AbortController | null>(null);
  const currentInitial = useRef(initial);
  const [conversation, setConversation] = useState<Conversation | null>(null);
  const [history, setHistory] = useState<Conversation[]>([]);
  const [messages, setMessages] = useState<Message[]>([]);
  const [cart, setCart] = useState<Cart | null>(null);
  const [profile, setProfile] = useState<Profile | null>(null);
  const [recommendations, setRecommendations] = useState<Recommendation[]>([]);
  const [restaurants, setRestaurants] = useState<RestaurantRecommendation[]>([]);
  const [pending, setPending] = useState<Pending | null>(null);
  const [order, setOrder] = useState<Order | null>(null);
  const [activity, setActivity] = useState<Activity[]>([]);
  const [streamText, setStreamText] = useState("");
  const [phase, setPhase] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [retry, setRetry] = useState(0);

  const remember = useCallback(
    (next: Conversation | null, url = false) => {
      active.current = next;
      setConversation(next);
      if (url && keepUrl) {
        const target = new URL(window.location.href);
        if (next) target.searchParams.set("conversation", next.id);
        else target.searchParams.delete("conversation");
        window.history.replaceState(null, "", target);
      }
    },
    [keepUrl],
  );
  const apply = useCallback(
    (info: ConversationDetail, url = false) => {
      remember({ id: info.id, revision: info.revision, updated_at: info.updated_at }, url);
      setMessages(info.messages);
      setPending(info.state.pending);
      setRecommendations([]);
      setRestaurants([]);
      setActivity([]);
      setStreamText("");
      setOrder(null);
    },
    [remember],
  );

  const reconcile = useCallback(
    async (id: string, signal: AbortSignal, url = false) => {
      for (let attempt = 0; attempt < 32; attempt += 1) {
        const [info, basket] = await Promise.all([
          get<ConversationDetail>(`conversations/${id}`, { signal }),
          get<{ cart: Cart | null }>("cart", { signal }),
        ]);
        if (signal.aborted) return;
        apply(info, url);
        setCart(basket.cart);
        if (!info.active_turn_id) return;
        setPhase("Recovering the active turn…");
        await wait(2000);
        if (signal.aborted) return;
      }
      throw new Error("Conversation is still running");
    },
    [get, apply],
  );

  // biome-ignore lint/correctness/useExhaustiveDependencies: Retry reloads the conversation and the cart.
  useEffect(() => {
    const controller = new AbortController();
    selected.current = controller;
    const signal = controller.signal;
    Promise.all([
      get<Conversation[]>("conversations", { signal }),
      get<Profile>("profile", { signal }),
      get<{ cart: Cart | null }>("cart", { signal }),
    ])
      .then(async ([items, preferences, basket]) => {
        if (signal.aborted) return;
        setHistory(items);
        setProfile(preferences);
        setCart(basket.cart);
        const preferred = items.find((item) => item.id === currentInitial.current) ?? items[0];
        if (preferred) await reconcile(preferred.id, signal, true);
      })
      .catch((cause) => {
        if (!signal.aborted) setError(errorText(cause));
      })
      .finally(() => {
        if (!signal.aborted) {
          setLoading(false);
          setPhase("");
        }
      });
    return () => {
      controller.abort();
      selected.current?.abort();
      work.current?.abort();
    };
  }, [get, reconcile, retry]);

  async function select(id: string) {
    if (id === active.current?.id) return;
    selected.current?.abort();
    work.current?.abort();
    work.current = null;
    const controller = new AbortController();
    selected.current = controller;
    setBusy(false);
    setLoading(true);
    setError("");
    setActivity([]);
    setStreamText("");
    setOrder(null);
    try {
      await reconcile(id, controller.signal, true);
    } catch (cause) {
      if (!controller.signal.aborted) setError(errorText(cause));
    } finally {
      if (!controller.signal.aborted) {
        setLoading(false);
        setPhase("");
      }
    }
  }

  async function create(signal: AbortSignal) {
    const next = await get<Conversation>("conversations", { method: "POST", signal });
    if (signal.aborted) return next;
    remember(next, true);
    setHistory((rows) => [next, ...rows]);
    setMessages([]);
    setRecommendations([]);
    setRestaurants([]);
    setPending(null);
    setOrder(null);
    setActivity([]);
    return next;
  }

  async function startNew() {
    if (work.current || loading) return;
    const controller = new AbortController();
    work.current = controller;
    setBusy(true);
    setError("");
    setStreamText("");
    try {
      await create(controller.signal);
    } catch (cause) {
      if (!controller.signal.aborted) setError(errorText(cause));
    } finally {
      if (work.current === controller) {
        work.current = null;
        setBusy(false);
      }
    }
  }

  async function submit(
    command:
      | { text: string }
      | { control: CartControl }
      | { decision: "approve" | "decline"; action: Pending },
  ) {
    if (work.current || loading) return false;
    const controller = new AbortController();
    const signal = controller.signal;
    work.current = controller;
    setBusy(true);
    setPhase("Connecting to Genie…");
    setError("");
    setActivity([]);
    setStreamText("");
    let displayedError = false;
    let feedback: string | undefined;
    let cid: string | null = null;
    try {
      const convo = active.current ?? (await create(signal));
      cid = convo.id;
      const id = crypto.randomUUID();
      const action = "action" in command;
      const path = `conversations/${convo.id}/${action ? "actions" : "turns"}`;
      const expected_revision = convo.revision;
      const body = action
        ? {
            action_id: id,
            expected_revision,
            preview_ref: command.action.reference,
            stage: command.action.stage,
            decision: command.decision,
          }
        : "text" in command
          ? { turn_id: id, expected_revision, text: command.text }
          : {
              turn_id: id,
              expected_revision,
              cart_control: {
                expected_cart_version: cart?.version ?? 0,
                ...command.control,
              },
            };
      if ("text" in command) setMessages((rows) => [...rows, { role: "user", text: command.text }]);
      let cursor = 0;
      let finished = false;
      function receive(seq: number, event: TurnEvent) {
        cursor = seq;
        if (signal.aborted) return;
        switch (event.type) {
          case "turn_started":
            setPhase("Genie is reading your request…");
            break;
          case "tool_started":
            setActivity((rows) => [...rows, event]);
            setPhase(event.operation);
            break;
          case "tool_finished":
            if (event.status === "ok") feedback = mutationMessages[event.operation] ?? feedback;
            setActivity((rows) => {
              const index = rows.findLastIndex(
                (row) => row.operation === event.operation && row.status === "running",
              );
              return index < 0
                ? [...rows, event]
                : rows.map((row, position) => (position === index ? event : row));
            });
            setPhase("Preparing your response…");
            break;
          case "message_delta":
            setStreamText((previous) => previous + event.text);
            break;
          case "recommendations":
            setRecommendations(event.items);
            setRestaurants(event.restaurants ?? []);
            break;
          case "cart_updated":
            setCart(event.cart);
            break;
          case "preview_ready":
          case "approval_required":
            setPending(event.action);
            break;
          case "order_updated":
            setOrder(event.order);
            break;
          case "turn_error":
            displayedError = true;
            setError(event.message);
            feedback = event.message;
            break;
          case "turn_finished":
            finished = true;
            break;
        }
      }
      for (let attempt = 0; attempt < 2 && !finished; attempt += 1) {
        try {
          const init = jsonBody(body);
          const headers = new Headers(init.headers);
          headers.set("Accept", "text/event-stream");
          if (cursor) headers.set("Last-Event-ID", String(cursor));
          await readEvents(await request(path, { ...init, headers, signal }), cursor, receive);
          if (!finished) throw new Error("Interrupted response");
        } catch (cause) {
          if (signal.aborted || attempt || (cause instanceof ApiError && cause.status < 500))
            throw cause;
          setPhase("Reconnecting to the same turn…");
        }
      }
      await reconcile(convo.id, signal);
      setHistory(await get<Conversation[]>("conversations", { signal }));
      if (feedback && !signal.aborted) notify(feedback, displayedError);
      return !displayedError;
    } catch (cause) {
      if (!signal.aborted) {
        setError(errorText(cause));
        notify(errorText(cause), true);
        if (cid) await reconcile(cid, signal).catch(() => undefined);
      }
      return false;
    } finally {
      if (work.current === controller) {
        work.current = null;
        setBusy(false);
        setStreamText("");
        setPhase("");
      }
    }
  }
  return {
    conversation,
    history,
    messages,
    cart,
    profile,
    recommendations,
    restaurants,
    pending,
    order,
    activity,
    streamText,
    phase,
    error,
    busy,
    loading,
    select,
    startNew,
    submit,
    reload: () => {
      setError("");
      setLoading(true);
      currentInitial.current = active.current?.id ?? null;
      setRetry(retry + 1);
    },
  };
}
