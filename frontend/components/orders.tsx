"use client";

import { ArrowRight, Check, Clock3, History, PackageCheck, RefreshCw } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";
import { errorText, jsonBody } from "../lib/http";
import { label, money, type Order, type Orders as OrdersResponse } from "../lib/types";
import { useSession } from "./auth";
import { PageShell } from "./page-shell";
import { useToast } from "./toasts";
import { Back, Empty, ErrorNotice, Modal } from "./ui";

const timestamps = (value: string) =>
  new Intl.DateTimeFormat("en-IN", {
    dateStyle: "medium",
    timeStyle: "short",
    timeZone: "Asia/Kolkata",
  }).format(new Date(value));
const lifecycle = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"] as const;

function Items({ order }: { order: Order }) {
  return (
    <ul className="order-lines">
      {order.items.map((item) => (
        <li key={item.dish_id}>
          <div>
            <strong>
              {item.quantity} × {item.name}
            </strong>
            <small>{money(item.unit_price_paise)} each</small>
          </div>
          <strong>{money(item.line_total_paise)}</strong>
        </li>
      ))}
    </ul>
  );
}

export function Orders() {
  const { get } = useSession();
  const [rows, setRows] = useState<Order[]>([]);
  const [offset, setOffset] = useState<number | null>(0);
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);
  // biome-ignore lint/correctness/useExhaustiveDependencies: The retry button reruns the first-page read.
  useEffect(() => {
    const controller = new AbortController();
    get<OrdersResponse>("orders?limit=10", { signal: controller.signal })
      .then((value) => {
        if (!controller.signal.aborted) {
          setRows(value.orders);
          setOffset(value.next_offset);
        }
      })
      .catch((cause) => {
        if (!controller.signal.aborted) setError(errorText(cause));
      })
      .finally(() => {
        if (!controller.signal.aborted) setBusy(false);
      });
    return () => controller.abort();
  }, [get, retry]);
  async function more() {
    if (offset === null || busy) return;
    setBusy(true);
    setError("");
    try {
      const value = await get<OrdersResponse>(`orders?limit=10&offset=${offset}`);
      setRows((previous) => [
        ...previous,
        ...value.orders.filter((item) => !previous.some((row) => row.id === item.id)),
      ]);
      setOffset(value.next_offset);
    } catch (cause) {
      setError(errorText(cause));
    } finally {
      setBusy(false);
    }
  }
  return (
    <PageShell>
      <div className="page-heading">
        <div className="kicker">
          <History size={16} /> SIMULATED ORDERS
        </div>
        <h1>Order history</h1>
        <p>See past orders, item prices, and current status.</p>
      </div>
      <ErrorNotice>{error}</ErrorNotice>
      {error && (
        <button
          className="button outline"
          type="button"
          onClick={() => {
            setError("");
            setBusy(true);
            setRetry(retry + 1);
          }}
        >
          Try again
        </button>
      )}
      {busy && !rows.length && (
        <p role="status" className="loading-card">
          Loading orders…
        </p>
      )}
      {!busy && !error && !rows.length && (
        <Empty icon={<PackageCheck size={29} />} title="No orders yet">
          <Link href="/genie">Start an order with Genie</Link>
        </Empty>
      )}
      <div className="order-grid">
        {rows.map((order) => (
          <article key={order.id} className="surface padded">
            <div className="order-card-head">
              <div>
                <h2>{order.restaurant_name}</h2>
                <p className="muted small">{timestamps(order.placed_at)} IST</p>
              </div>
              <span className="tag">{label(order.status)}</span>
            </div>
            <p className="order-id">Order {order.id}</p>
            <Items order={order} />
            <div className="approval-line">
              <strong>{money(order.total_paise)}</strong>
              <Link href={`/orders/${order.id}`} className="button outline">
                View & track <ArrowRight size={16} />
              </Link>
            </div>
          </article>
        ))}
      </div>
      {offset !== null && rows.length > 0 && (
        <button className="button outline" type="button" disabled={busy} onClick={more}>
          More orders
        </button>
      )}
    </PageShell>
  );
}

export function Track({ id }: { id: string }) {
  const { get } = useSession();
  const notify = useToast();
  const [order, setOrder] = useState<Order | null>(null);
  const [error, setError] = useState("");
  const [confirm, setConfirm] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [refresh, setRefresh] = useState(0);
  // biome-ignore lint/correctness/useExhaustiveDependencies: Reconnection and explicit refresh restart polling.
  useEffect(() => {
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    let attempts = 0;
    async function poll() {
      try {
        const value = await get<Order>(`orders/${id}`, { signal: controller.signal });
        if (controller.signal.aborted) return;
        setOrder(value);
        if (value.status !== "DELIVERED" && value.status !== "CANCELLED" && ++attempts < 12) {
          timer = setTimeout(poll, 5000);
        }
      } catch (cause) {
        if (!controller.signal.aborted) setError(errorText(cause));
      }
    }
    const online = () => {
      setError("");
      setRefresh((value) => value + 1);
    };
    window.addEventListener("online", online);
    void poll();
    return () => {
      controller.abort();
      clearTimeout(timer);
      window.removeEventListener("online", online);
    };
  }, [get, id, refresh]);
  async function cancel() {
    if (cancelling) return;
    setCancelling(true);
    setError("");
    try {
      setOrder(await get<Order>(`orders/${id}/cancel`, jsonBody({})));
      notify("Order cancelled.");
    } catch (cause) {
      setError(errorText(cause));
      notify(errorText(cause), true);
    } finally {
      setCancelling(false);
      setConfirm(false);
      setRefresh((value) => value + 1);
    }
  }
  return (
    <PageShell>
      <Back href="/orders">Order history</Back>
      <div className="page-heading">
        <div className="kicker">
          <Clock3 size={16} /> SIMULATED TRACKING
        </div>
        <h1>Track your order</h1>
        <p>
          Timeline events show the simulator’s progress. The delivery ETA is estimated separately.
        </p>
      </div>
      <ErrorNotice>{error}</ErrorNotice>
      {!order && !error && (
        <p role="status" className="loading-card">
          Loading order status…
        </p>
      )}
      {order && (
        <div className="tracking-grid">
          <section className="surface padded">
            <div className="order-card-head">
              <div>
                <h2>Order progress</h2>
                <p role="status" className="muted">
                  {label(order.status)}
                </p>
              </div>
              <button
                type="button"
                className="icon-button"
                aria-label="Refresh order status"
                onClick={() => {
                  setError("");
                  setRefresh(refresh + 1);
                }}
              >
                <RefreshCw size={19} />
              </button>
            </div>
            <ol className="timeline">
              {(order.status === "CANCELLED"
                ? order.events.map((event) => event.status)
                : lifecycle
              ).map((status) => {
                const recorded = order.events.find((event) => event.status === status);
                return (
                  <li key={status} className={recorded ? "complete" : ""}>
                    <span className="timeline-dot">{recorded ? <Check size={15} /> : null}</span>
                    <div>
                      <strong>{label(status)}</strong>
                      <p className="muted small">
                        {recorded ? `${timestamps(recorded.effective_at)} IST` : "Waiting"}
                      </p>
                    </div>
                  </li>
                );
              })}
            </ol>
            {order.status !== "CANCELLED" && (
              <p className="notice">
                Estimated delivery {timestamps(order.estimated_delivery_at)} IST (
                {order.eta_minutes} min at placement).
              </p>
            )}
            {["PLACED", "ACCEPTED"].includes(order.status) && (
              <button className="button outline" type="button" onClick={() => setConfirm(true)}>
                Cancel order
              </button>
            )}
          </section>
          <section className="surface padded">
            <h2>{order.restaurant_name}</h2>
            <p className="muted">{order.city}</p>
            <p className="order-id">Order {order.id}</p>
            <Items order={order} />
            <div className="approval-line">
              <span>Total payable</span>
              <strong>{money(order.total_paise)}</strong>
            </div>
          </section>
        </div>
      )}
      {error && !order && (
        <button
          className="button outline"
          type="button"
          onClick={() => {
            setError("");
            setRefresh(refresh + 1);
          }}
        >
          Try again
        </button>
      )}
      {confirm && (
        <Modal title="Cancel this order?" close={() => setConfirm(false)}>
          <p>The order can be cancelled until preparation begins.</p>
          <div className="action-row">
            <button
              type="button"
              className="button outline"
              disabled={cancelling}
              onClick={() => setConfirm(false)}
            >
              Keep order
            </button>
            <button type="button" className="button primary" disabled={cancelling} onClick={cancel}>
              {cancelling ? "Cancelling…" : "Confirm cancellation"}
            </button>
          </div>
        </Modal>
      )}
    </PageShell>
  );
}
