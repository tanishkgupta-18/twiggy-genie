"use client";

import {
  ArrowUp,
  Check,
  ChevronDown,
  Clock3,
  Flame,
  Leaf,
  LoaderCircle,
  LogOut,
  MapPin,
  Menu as MenuIcon,
  MessageCircle,
  Mic,
  Plus,
  ShoppingBag,
  Sparkles,
  Square,
  Volume2,
  XCircle,
} from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { type FormEvent, useEffect, useRef, useState } from "react";
import { errorText } from "../lib/http";
import type { RestaurantRecommendation } from "../lib/types";
import {
  type Activity,
  type CartControl,
  label,
  type Menu,
  money,
  type Recommendation,
} from "../lib/types";
import { useOrdering } from "../lib/use-ordering";
import { useVoice } from "../lib/use-voice";
import { useSession } from "./auth";
import { ApprovalCard, CartPanel } from "./cart";
import { useCartSwitch } from "./cart-switch";
import { DishCard, RestaurantInfo } from "./catalog";
import { Navigation } from "./page-shell";
import { Brand, ErrorNotice, Modal } from "./ui";

const prompts = [
  { title: "Something spicy", text: "Order something spicy under ₹300.", icon: Flame },
  { title: "Jain-friendly food", text: "Find Jain-friendly food.", icon: Leaf },
  {
    title: "Veg, no peanuts",
    text: "Recommend vegetarian dishes without peanuts.",
    icon: ShieldIcon,
  },
  {
    title: "Ready in 30 minutes",
    text: "Find something that arrives within 30 minutes.",
    icon: Clock3,
  },
];

function ShieldIcon({ size }: { size?: number }) {
  return <Sparkles size={size} />;
}

function ToolTrace({ activity }: { activity: Activity[] }) {
  if (!activity.length) return null;
  return (
    <details className="tool-trace" open>
      <summary>
        <Sparkles size={15} /> Tool activity <ChevronDown size={14} />
      </summary>
      <ol>
        {activity.map((item, index) => (
          // biome-ignore lint/suspicious/noArrayIndexKey: Tool rows follow journal order within one turn.
          <li key={`${item.operation}-${index}`}>
            {item.status === "running" ? (
              <LoaderCircle size={15} className="spin" />
            ) : item.status === "ok" ? (
              <Check size={15} className="green" />
            ) : (
              <XCircle size={15} className="red" />
            )}
            {item.operation}
            <small>
              {item.status === "running"
                ? "Running"
                : item.status === "error"
                  ? "Could not complete"
                  : item.elapsed_ms == null
                    ? "Done"
                    : `${item.elapsed_ms} ms`}
            </small>
          </li>
        ))}
      </ol>
    </details>
  );
}

function Recommendations({
  items,
  add,
  disabled,
}: {
  items: Recommendation[];
  add: (item: Recommendation) => void;
  disabled: boolean;
}) {
  if (!items.length) return null;
  return (
    <section className="recommendations" aria-label="Recommended dishes">
      <h2>Recommended dishes</h2>
      <div className="dish-grid">
        {items.map((item) => (
          <DishCard key={item.dish.id} {...item} disabled={disabled} add={() => add(item)} />
        ))}
      </div>
    </section>
  );
}

function RestaurantRecommendations({ items }: { items: RestaurantRecommendation[] }) {
  if (!items.length) return null;
  return (
    <section className="recommendations" aria-label="Recommended restaurants">
      <h2>Recommended restaurants</h2>
      <div className="dish-grid">
        {items.map(({ restaurant, reason }) => (
          <article key={restaurant.id} className="surface padded">
            <RestaurantInfo restaurant={restaurant} eta={restaurant.min_eta_minutes} />
            <p className="small">{reason}</p>
            <p className="small">Eligible dishes from {money(restaurant.min_price_paise)}</p>
            <p className="muted small">
              {restaurant.eligible_dishes
                .slice(0, 2)
                .map((dish) => dish.name)
                .join(" · ")}
            </p>
          </article>
        ))}
      </div>
    </section>
  );
}

export function Workspace() {
  const query = useSearchParams();
  const state = useOrdering(query.get("conversation"), true);
  const { user, signOut, get } = useSession();
  const router = useRouter();
  const [draft, setDraft] = useState("");
  const voice = useVoice((text) =>
    setDraft((value) => [value.trim(), text].filter(Boolean).join(" ").slice(0, 1600)),
  );
  const [sheet, setSheet] = useState<"history" | "cart" | null>(null);
  const [restaurant, setRestaurant] = useState<string>();
  const [signoutError, setSignoutError] = useState("");
  const [leaving, setLeaving] = useState(false);
  const bottom = useRef<HTMLDivElement>(null);
  const conversationArea = useRef<HTMLDivElement>(null);
  const [nearEnd, setNearEnd] = useState(true);
  const cartId = state.cart?.restaurant_id;
  useEffect(() => {
    if (!cartId) {
      setRestaurant(undefined);
      return;
    }
    const controller = new AbortController();
    get<Menu>(`restaurants/${cartId}/menu?limit=1`, { signal: controller.signal })
      .then((data) => {
        if (!controller.signal.aborted) setRestaurant(data.restaurant.name);
      })
      .catch(() => {
        if (!controller.signal.aborted) setRestaurant(undefined);
      });
    return () => controller.abort();
  }, [cartId, get]);
  // biome-ignore lint/correctness/useExhaustiveDependencies: Keep the latest visible when streamed content changes.
  useEffect(() => {
    if (nearEnd) bottom.current?.scrollIntoView({ block: "nearest" });
  }, [
    nearEnd,
    state.messages,
    state.streamText,
    state.pending,
    state.order,
    state.recommendations,
    state.restaurants,
    state.activity,
  ]);

  function send(event?: FormEvent) {
    event?.preventDefault();
    const text = draft.trim();
    if (!text || state.loading || state.busy || voice.listening) return;
    setDraft("");
    setNearEnd(true);
    void state.submit({ text });
  }

  function control(command: CartControl) {
    setNearEnd(true);
    void state.submit({ control: command });
  }
  const cartSwitch = useCartSwitch(state.cart, control);
  const unavailable = state.busy || state.loading;
  const count = state.cart?.items.reduce((value, item) => value + item.quantity, 0) ?? 0;
  async function logout() {
    setLeaving(true);
    setSignoutError("");
    try {
      await signOut();
      router.replace("/login");
    } catch (cause) {
      setSignoutError(errorText(cause));
      setLeaving(false);
    }
  }
  const sidebar = (
    <>
      <Brand />
      <button
        type="button"
        className="button primary full"
        disabled={unavailable}
        onClick={() => {
          setSheet(null);
          setNearEnd(true);
          void state.startNew();
        }}
      >
        <Plus size={18} /> New conversation
      </button>
      <Navigation close={() => setSheet(null)} />
      <div className="history">
        <h2>Conversations</h2>
        {state.loading && !state.history.length ? (
          <p className="muted small" role="status">
            Loading history…
          </p>
        ) : !state.history.length ? (
          <p className="muted small">Your conversations will appear here.</p>
        ) : (
          <ul>
            {state.history.map((item, index) => (
              <li key={item.id}>
                <button
                  type="button"
                  aria-current={state.conversation?.id === item.id ? "true" : undefined}
                  onClick={() => {
                    setSheet(null);
                    setNearEnd(true);
                    void state.select(item.id);
                  }}
                >
                  <MessageCircle size={15} />
                  <span>
                    {`Conversation ${state.history.length - index}`}
                    <small>
                      {new Date(item.updated_at).toLocaleDateString("en-IN", {
                        month: "short",
                        day: "numeric",
                      })}
                    </small>
                  </span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>
      <div className="account-menu">
        <div className="avatar">{user?.email.slice(0, 1).toUpperCase()}</div>
        <div>
          <strong>Your account</strong>
          <small>{user?.email}</small>
        </div>
        <button
          type="button"
          className="icon-button"
          disabled={leaving}
          onClick={logout}
          aria-label="Log out"
        >
          <LogOut size={17} />
        </button>
      </div>
      <ErrorNotice>{signoutError}</ErrorNotice>
    </>
  );
  const cartProps = {
    cart: state.cart,
    profile: state.profile,
    restaurant,
    busy: unavailable,
    control,
  };
  return (
    <main className="workspace">
      <aside className="sidebar" aria-label="Conversations and navigation">
        {sidebar}
      </aside>
      <section className="chat">
        <header className="chat-header">
          <div>
            <button
              type="button"
              className="icon-button mobile-nav"
              aria-label="Open navigation"
              onClick={() => setSheet("history")}
            >
              <MenuIcon size={22} />
            </button>
            <span className="brand-mark">
              <Sparkles size={18} />
            </span>
            <div>
              <h1>Genie</h1>
              <span className="muted small">Your AI food assistant</span>
            </div>
          </div>
          <div>
            <Link href="/preferences" className="location">
              <MapPin size={16} /> {state.profile?.city ?? "Set location"}
            </Link>
            <button
              type="button"
              className="button outline mobile-cart"
              aria-label={`Open cart, ${count} items`}
              onClick={() => setSheet("cart")}
            >
              <ShoppingBag size={18} /> {count}
            </button>
          </div>
        </header>
        <div
          className="chat-scroll"
          ref={conversationArea}
          onScroll={(event) => {
            const element = event.currentTarget;
            setNearEnd(element.scrollHeight - element.scrollTop - element.clientHeight < 150);
          }}
        >
          <div className="chat-width">
            {!state.messages.length && !state.loading && !state.busy && (
              <div className="welcome">
                <span className="welcome-mark">
                  <Sparkles size={30} />
                </span>
                <h2>What are you craving?</h2>
                <p>
                  Tell Genie what sounds good. Add your budget, diet, or delivery time to narrow it
                  down.
                </p>
                {!state.profile?.city && (
                  <Link className="button outline" href="/onboarding">
                    <MapPin size={16} /> Set delivery preferences
                  </Link>
                )}
                <div className="prompt-grid">
                  {prompts.map(({ title, text, icon: Icon }) => (
                    <button
                      type="button"
                      key={title}
                      className="prompt"
                      onClick={() => {
                        setNearEnd(true);
                        void state.submit({ text });
                      }}
                    >
                      <Icon size={18} />
                      <span>
                        {title}
                        <small>{text}</small>
                      </span>
                    </button>
                  ))}
                </div>
                <Link className="back-link" href="/orders">
                  View past orders
                </Link>
              </div>
            )}
            {state.loading && (
              <div className="loading-card" role="status">
                Loading conversation…
              </div>
            )}
            <section className="messages" aria-label="Conversation messages">
              {state.messages.map((message, index) => (
                // biome-ignore lint/suspicious/noArrayIndexKey: Messages render in journal order with no row state.
                <div key={`${index}-${message.role}`} className="chat-turn">
                  <div className={`message ${message.role}`}>
                    {message.role === "assistant" && (
                      <div className="message-author">
                        <Sparkles size={15} /> Genie
                      </div>
                    )}
                    <p>{message.text}</p>
                    {message.role === "assistant" && voice.synthesis && (
                      <button
                        type="button"
                        className="voice-read"
                        aria-label={
                          voice.speaking === index ? "Stop speaking" : "Read response aloud"
                        }
                        disabled={voice.listening}
                        onClick={() =>
                          voice.speaking === index
                            ? voice.stopSpeaking()
                            : voice.readAloud(index, message.text)
                        }
                      >
                        {voice.speaking === index ? <Square size={15} /> : <Volume2 size={17} />}
                      </button>
                    )}
                  </div>
                  {message.artifacts && (
                    <>
                      <ToolTrace activity={message.artifacts.activity} />
                      <RestaurantRecommendations items={message.artifacts.restaurants ?? []} />
                      <Recommendations
                        items={message.artifacts.recommendations}
                        add={cartSwitch.add}
                        disabled={unavailable}
                      />
                      {message.artifacts.cart_snapshot?.cart && (
                        <p className="muted small">
                          Cart at this turn ·{" "}
                          {money(message.artifacts.cart_snapshot.cart.total_paise)}
                        </p>
                      )}
                      {message.artifacts.order_snapshot && (
                        <p className="notice success order-update">
                          Order {label(message.artifacts.order_snapshot.order.status)} ·{" "}
                          {money(message.artifacts.order_snapshot.order.total_paise)}
                          <Link href={`/orders/${message.artifacts.order_snapshot.order.id}`}>
                            Track order
                          </Link>
                        </p>
                      )}
                    </>
                  )}
                </div>
              ))}
            </section>
            <ToolTrace activity={state.activity} />
            {state.busy && (
              <p role="status" className="stream-progress">
                <LoaderCircle size={15} className="spin" />
                {state.phase || "Processing your request…"}
              </p>
            )}
            {state.streamText && (
              <div className="message assistant">
                <div className="message-author">
                  <Sparkles size={15} /> Genie
                </div>
                <p>{state.streamText}</p>
              </div>
            )}
            <Recommendations
              items={state.recommendations}
              add={cartSwitch.add}
              disabled={unavailable}
            />
            <RestaurantRecommendations items={state.restaurants} />
            {state.pending && (
              <ApprovalCard
                action={state.pending}
                restaurant={restaurant}
                busy={unavailable}
                decide={(decision) => {
                  if (state.pending) void state.submit({ decision, action: state.pending });
                }}
                refresh={() => control({ operation: "review" })}
              />
            )}
            {state.order && (
              <div className="notice success order-update">
                <Check size={18} />
                <span>
                  Order {label(state.order.status)} · {money(state.order.total_paise)}
                </span>
                <Link href={`/orders/${state.order.id}`}>Track order</Link>
              </div>
            )}
            {state.error && (
              <>
                <ErrorNotice>{state.error}</ErrorNotice>
                <button
                  className="button text-button"
                  type="button"
                  disabled={unavailable}
                  onClick={state.reload}
                >
                  Refresh conversation and cart
                </button>
              </>
            )}
            <div ref={bottom} />
          </div>
        </div>
        <footer className="composer-area">
          {(voice.recognition || voice.synthesis) && (
            <div className="voice-options">
              <label>
                Speech language
                <select
                  value={voice.language}
                  onChange={(event) => voice.setLanguage(event.target.value)}
                  disabled={voice.listening}
                >
                  <option value="en-IN">English</option>
                  <option value="hi-IN">Hindi</option>
                </select>
              </label>
              {voice.listening && (
                <span className="voice-recording" role="status">
                  Listening…
                </span>
              )}
            </div>
          )}
          {voice.error && <p role="alert">{voice.error}</p>}
          {voice.recognition === false && (
            <p>Microphone input is unavailable here. You can type your message.</p>
          )}
          <form onSubmit={send} className="composer">
            <textarea
              aria-label="Message Genie"
              placeholder="Message Genie…"
              value={draft}
              onChange={(event) => setDraft(event.target.value)}
              maxLength={1600}
              rows={1}
              onKeyDown={(event) => {
                if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
                  event.preventDefault();
                  send();
                }
              }}
            />
            {voice.recognition && (
              <button
                type="button"
                className={voice.listening ? "voice-mic recording" : "voice-mic"}
                aria-label={voice.listening ? "Stop listening" : "Start listening"}
                disabled={unavailable && !voice.listening}
                onClick={voice.toggleMicrophone}
              >
                {voice.listening ? <Square size={17} /> : <Mic size={19} />}
              </button>
            )}
            <button
              className="send-button"
              type="submit"
              disabled={!draft.trim() || unavailable || voice.listening}
              aria-label="Send message"
            >
              <ArrowUp size={22} />
            </button>
          </form>
          <p>Catalog-based recommendations · Simulated orders</p>
        </footer>
      </section>
      <aside className="cart-panel" aria-label="Live cart">
        <CartPanel {...cartProps} />
      </aside>
      {sheet === "history" && (
        <Modal title="Menu" close={() => setSheet(null)} className="sheet navigation-sheet">
          <div className="sheet-sidebar">{sidebar}</div>
        </Modal>
      )}
      {sheet === "cart" && (
        <Modal title="Your cart" close={() => setSheet(null)} className="sheet">
          <CartPanel {...cartProps} close={() => setSheet(null)} />
        </Modal>
      )}
      {cartSwitch.dialog}
    </main>
  );
}
