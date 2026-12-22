"use client";

import { Check, Clipboard, Eye, EyeOff, KeyRound, Plug } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";
import { ApiError, errorText } from "../lib/http";
import { useSession } from "./auth";
import { useToast } from "./toasts";
import { Brand, ErrorNotice } from "./ui";

const mandatory = [
  "search_restaurants",
  "get_menu",
  "add_to_cart",
  "view_cart",
  "preview_order",
  "place_order",
  "track_order",
  "cancel_order",
];

export function MCPSettings({ endpoint }: { endpoint: string | null }) {
  const { get } = useSession();
  const notify = useToast();
  const [token, setToken] = useState("");
  const [busy, setBusy] = useState(false);
  const [show, setShow] = useState(false);
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState("");
  const [needsLogin, setNeedsLogin] = useState(false);
  const [expiry, setExpiry] = useState<number | null>(null);
  useEffect(() => {
    if (!expiry) return;
    const timer = setTimeout(
      () => {
        setToken("");
        setShow(false);
        setCopied(false);
        setExpiry(null);
      },
      Math.max(0, expiry - Date.now()),
    );
    return () => clearTimeout(timer);
  }, [expiry]);
  async function generate() {
    setBusy(true);
    setCopied(false);
    setShow(false);
    setError("");
    setNeedsLogin(false);
    try {
      const issued = await get<{ token: string }>("auth/mcp-token", { method: "POST" });
      setToken(issued.token);
      const claims = JSON.parse(
        atob(issued.token.split(".")[1].replaceAll("-", "+").replaceAll("_", "/")),
      );
      setExpiry(typeof claims.exp === "number" ? claims.exp * 1000 : null);
    } catch (cause) {
      if (cause instanceof ApiError && cause.status === 401) setNeedsLogin(true);
      else setError(errorText(cause));
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="subpage">
      <header className="subpage-header">
        <Brand />
        <Link href="/genie" className="button outline">
          Open Genie
        </Link>
      </header>
      <main className="page-content mcp-page">
        <div className="page-heading">
          <div className="kicker">
            <Plug size={16} /> EXTERNAL ASSISTANTS
          </div>
          <h1>Connect with MCP</h1>
          <p>
            Use your Twiggy account with an assistant that supports bearer-authenticated Streamable
            HTTP.
          </p>
        </div>
        <section className="surface padded form-stack">
          <h2>Connection settings</h2>
          <dl className="settings-list">
            <div>
              <dt>Endpoint</dt>
              <dd>
                {endpoint ? <code>{endpoint}</code> : "Set MCP_PUBLIC_URL for this environment."}
              </dd>
            </div>
            <div>
              <dt>Transport</dt>
              <dd>Streamable HTTP</dd>
            </div>
            <div>
              <dt>Authentication</dt>
              <dd>Authorization: Bearer &lt;your token&gt;</dd>
            </div>
          </dl>
          <ol className="instructions">
            <li>Open MCP Inspector and select Streamable HTTP.</li>
            <li>Enter the endpoint and add the Authorization header using a generated token.</li>
            <li>Connect, then list the available tools.</li>
          </ol>
          <p className="notice">
            External clients must show the exact preview and obtain human approval before placement.
            Orders above ₹2,000 need separate acknowledgement.
          </p>
          <Link href="https://modelcontextprotocol.io/docs/tools/inspector" className="back-link">
            MCP Inspector documentation
          </Link>
        </section>
        <section className="surface padded form-stack">
          <h2>
            <KeyRound size={19} /> Your MCP token
          </h2>
          <p className="muted">
            Create a short-lived token tied to your current session. Keep it private. Logging out
            revokes the session.
          </p>
          <button type="button" disabled={busy} className="button primary" onClick={generate}>
            {busy ? "Generating…" : token ? "Generate a new MCP token" : "Generate MCP token"}
          </button>
          {needsLogin && (
            <p className="notice">
              <Link href="/login?next=/mcp">Sign in</Link> to generate a token.
            </p>
          )}
          <ErrorNotice>{error}</ErrorNotice>
          {token && (
            <div className="token-box">
              <label>
                MCP bearer token
                <input
                  type={show ? "text" : "password"}
                  aria-label="MCP bearer token"
                  readOnly
                  autoComplete="off"
                  value={token}
                />
              </label>
              <button
                type="button"
                className="icon-button"
                aria-label={show ? "Hide token" : "Show token"}
                onClick={() => setShow(!show)}
              >
                {show ? <EyeOff size={18} /> : <Eye size={18} />}
              </button>
              <button
                type="button"
                className="button outline"
                onClick={async () => {
                  try {
                    await navigator.clipboard.writeText(token);
                    setCopied(true);
                    notify("MCP token copied.");
                  } catch {
                    setError("Clipboard unavailable. Reveal the token to copy it manually.");
                    notify("Clipboard unavailable.", true);
                  }
                }}
              >
                {copied ? <Check size={16} /> : <Clipboard size={16} />}
                {copied ? "Copied" : "Copy token"}
              </button>
              {expiry && (
                <small>Expires {new Date(expiry).toLocaleTimeString()} (local time)</small>
              )}
            </div>
          )}
        </section>
        <section className="surface padded">
          <h2>Mandatory tools</h2>
          <ul className="tool-list">
            {mandatory.map((tool) => (
              <li key={tool}>
                <code>{tool}</code>
              </li>
            ))}
          </ul>
        </section>
      </main>
    </div>
  );
}
