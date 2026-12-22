"use client";

import { usePathname, useRouter } from "next/navigation";
import {
  createContext,
  type ReactNode,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { ApiError, checked, jsonBody } from "../lib/http";
import type { User } from "../lib/types";

type Session = {
  user: User | null;
  request: (path: string, init?: RequestInit) => Promise<Response>;
  get: <T>(path: string, init?: RequestInit) => Promise<T>;
  restore: () => Promise<User | null>;
  credentials: (mode: "login" | "signup", email: string, password: string) => Promise<void>;
  signOut: () => Promise<void>;
};
const Context = createContext<Session | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const access = useRef<string | null>(null);
  const pending = useRef<Promise<string | null> | null>(null);
  const generation = useRef(0);
  const [user, setUser] = useState<User | null>(null);
  const refresh = useCallback((): Promise<string | null> => {
    if (pending.current) return pending.current;
    const stamp = generation.current;
    async function rotate() {
      if (generation.current !== stamp) return null;
      const response = await fetch("/api/auth/refresh", { method: "POST", cache: "no-store" });
      if (generation.current !== stamp) return null;
      if (response.status === 401) {
        access.current = null;
        setUser(null);
        return null;
      }
      await checked(response);
      const token = (await response.json()).token as string;
      if (generation.current !== stamp) return null;
      access.current = token;
      return token;
    }
    const flight = Promise.resolve(
      typeof navigator !== "undefined" && navigator.locks
        ? navigator.locks.request("twiggy-refresh-session", rotate)
        : rotate(),
    ).finally(() => {
      if (pending.current === flight) pending.current = null;
    });
    pending.current = flight;
    return flight;
  }, []);

  const request = useCallback(
    async (path: string, init: RequestInit = {}) => {
      const initial = access.current ?? (await refresh());
      if (!initial) throw new ApiError(401, "Sign in to continue.");
      async function send(token: string) {
        const headers = new Headers(init.headers);
        headers.set("Authorization", `Bearer ${token}`);
        return fetch(`/api/${path}`, { ...init, headers, cache: "no-store" });
      }
      const response = await send(initial);
      if (response.status !== 401 || init.signal?.aborted) return checked(response);
      const replacement =
        access.current && access.current !== initial ? access.current : await refresh();
      if (!replacement) throw new ApiError(401, "Sign in to continue.");
      const retry = await send(replacement);
      if (retry.status === 401) {
        access.current = null;
        setUser(null);
      }
      return checked(retry);
    },
    [refresh],
  );

  const get = useCallback(
    async <T,>(path: string, init?: RequestInit): Promise<T> => {
      const response = await request(path, init);
      return response.json() as Promise<T>;
    },
    [request],
  );

  const restore = useCallback(async () => {
    const stamp = generation.current;
    try {
      const me = await get<User>("auth/me");
      if (stamp !== generation.current) return null;
      setUser(me);
      return me;
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) return null;
      throw error;
    }
  }, [get]);

  const credentials = useCallback(
    async (mode: "login" | "signup", email: string, password: string) => {
      generation.current += 1;
      await pending.current?.catch(() => null);
      const response = await checked(
        await fetch(`/api/auth/${mode}`, jsonBody({ email, password })),
      );
      access.current = (await response.json()).token as string;
      await restore();
    },
    [restore],
  );

  const signOut = useCallback(async () => {
    generation.current += 1;
    await pending.current?.catch(() => null);
    await checked(await fetch("/api/auth/logout", { method: "POST", cache: "no-store" }));
    access.current = null;
    setUser(null);
  }, []);

  const value = useMemo(
    () => ({ user, request, get, restore, credentials, signOut }),
    [user, request, get, restore, credentials, signOut],
  );
  return <Context.Provider value={value}>{children}</Context.Provider>;
}

export function useSession() {
  const context = useContext(Context);
  if (!context) throw new Error("Missing authentication provider");
  return context;
}

export function Protected({ children }: { children: ReactNode }) {
  const { user, restore } = useSession();
  const pathname = usePathname();
  const router = useRouter();
  const [failed, setFailed] = useState(false);
  const [retry, setRetry] = useState(0);
  // biome-ignore lint/correctness/useExhaustiveDependencies: A manual retry rechecks the session.
  useEffect(() => {
    if (user) return;
    let active = true;
    restore()
      .then((me) => {
        if (!me && active) router.replace(`/login?next=${encodeURIComponent(pathname)}`);
      })
      .catch(() => {
        if (active) setFailed(true);
      });
    return () => {
      active = false;
    };
  }, [user, restore, pathname, router, retry]);
  if (user) return children;
  return (
    <main className="session-loading" aria-busy={!failed}>
      {failed ? (
        <>
          <p role="alert">Could not check your session.</p>
          <button
            type="button"
            className="button primary"
            onClick={() => {
              setFailed(false);
              setRetry(retry + 1);
            }}
          >
            Try again
          </button>
        </>
      ) : (
        <p role="status">Checking your session…</p>
      )}
    </main>
  );
}
