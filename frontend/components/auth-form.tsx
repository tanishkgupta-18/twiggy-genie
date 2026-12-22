"use client";

import { ArrowRight, Eye, EyeOff, LockKeyhole, Sparkles } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { type FormEvent, useState } from "react";
import { ApiError, errorText } from "../lib/http";
import { useSession } from "./auth";
import { Brand, ErrorNotice } from "./ui";

function destination(value: string | null) {
  return value &&
    /^\/(?:genie|explore|orders|preferences|mcp|onboarding)(?:\/[^?#\\]*)?$/.test(value)
    ? value
    : "/genie";
}

export function AuthForm({ mode }: { mode: "login" | "signup" }) {
  const signup = mode === "signup";
  const query = useSearchParams();
  const router = useRouter();
  const { credentials } = useSession();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [show, setShow] = useState(false);
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const form = new FormData(event.currentTarget);
    setBusy(true);
    setError("");
    try {
      await credentials(mode, String(form.get("email")), String(form.get("password")));
      router.replace(signup ? "/onboarding" : destination(query.get("next")));
    } catch (reason) {
      setError(
        reason instanceof ApiError && reason.status === 401
          ? "That email and password didn’t match."
          : errorText(reason),
      );
      setBusy(false);
    }
  }
  return (
    <main className="auth-layout">
      <section className="auth-main">
        <Brand />
        <div className="auth-panel">
          <div className="kicker">
            <Sparkles size={15} /> {signup ? "GET STARTED" : "YOUR ACCOUNT"}
          </div>
          <h1>{signup ? "Meet your Genie." : "Welcome back."}</h1>
          <p>
            {signup
              ? "Create an account to save your food preferences and start ordering."
              : "Sign in to pick up where you left off."}
          </p>
          <form onSubmit={submit} className="form-stack">
            <label>
              Email address
              <input type="email" name="email" autoComplete="email" maxLength={254} required />
            </label>
            <label>
              Password
              <span className="password-field">
                <input
                  type={show ? "text" : "password"}
                  name="password"
                  autoComplete={signup ? "new-password" : "current-password"}
                  minLength={signup ? 12 : undefined}
                  maxLength={128}
                  required
                />
                <button
                  type="button"
                  className="icon-button"
                  onClick={() => setShow(!show)}
                  aria-label={show ? "Hide password" : "Show password"}
                >
                  {show ? <EyeOff size={18} /> : <Eye size={18} />}
                </button>
              </span>
            </label>
            {signup && <small>Use at least 12 characters.</small>}
            <ErrorNotice>{error}</ErrorNotice>
            <button className="button primary full" type="submit" disabled={busy}>
              {busy ? "Connecting…" : signup ? "Create account" : "Sign in"}{" "}
              <ArrowRight size={17} />
            </button>
          </form>
          <p className="auth-switch">
            {signup ? "Already have an account?" : "New to Twiggy Genie?"}{" "}
            <Link href={signup ? "/login" : "/signup"}>{signup ? "Log in" : "Sign up"}</Link>
          </p>
        </div>
        <p className="auth-footer">
          <LockKeyhole size={14} /> Orders are simulated. No payment is collected.
        </p>
      </section>
      <aside className="auth-photo" aria-label="Illustrative food photograph">
        <div>
          <span className="brand-mark">
            <Sparkles size={19} />
          </span>
          <h2>
            Food that fits
            <br />
            your day.
          </h2>
        </div>
      </aside>
    </main>
  );
}
