"use client";

import { useCallback, useEffect, useRef, useState } from "react";

export type FailKind = "offline" | "notFound" | "signIn" | "refused";

export class Failure extends Error {
  constructor(public kind: FailKind, public code: string) {
    super(code);
  }
}

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(path, { cache: "no-store", ...init });
  } catch {
    throw new Failure("offline", "SERVICE_OFFLINE");
  }
  if (response.ok) return (await response.json()) as T;
  const body = (await response.json().catch(() => null)) as { error?: { code?: string } } | null;
  const code = body?.error?.code ?? "UNKNOWN";
  const kind =
    // A service that says which ability it lacks (503 VOICE_NEEDS_SARVAM) is not offline.
    code === "SERVICE_OFFLINE" || (response.status >= 500 && (code === "UNKNOWN" || code === "INTERNAL")) ? "offline"
    : response.status === 404 ? "notFound"
    : response.status === 401 ? "signIn"
    : "refused";
  throw new Failure(kind, code);
}

export const send = <T,>(path: string, body: unknown = {}) =>
  api<T>(path, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) });

export const asFailure = (error: unknown) =>
  error instanceof Failure ? error : new Failure("refused", "UNKNOWN");

/** Loads, and keeps looking: the worker changes things while the person watches. */
export function useLoad<T>(path: string | null, every = 4000) {
  const [state, setState] = useState<{ path: string | null; data?: T; failure?: Failure }>({ path });
  const latest = useRef(path);

  const reload = useCallback(async () => {
    if (!path) return;
    try {
      const data = await api<T>(path);
      if (latest.current === path) setState({ path, data });
    } catch (error) {
      // What was already shown stays, marked as old.
      if (latest.current === path) {
        setState((old) => ({ path, data: old.path === path ? old.data : undefined, failure: asFailure(error) }));
      }
    }
  }, [path]);

  useEffect(() => {
    latest.current = path;
    const first = setTimeout(reload, 0);
    const timer = every
      ? setInterval(() => document.visibilityState === "visible" && reload(), every)
      : undefined;
    return () => {
      clearTimeout(first);
      clearInterval(timer);
    };
  }, [path, reload, every]);

  const current = state.path === path ? state : { path };
  return { data: current.data, failure: current.failure, reload };
}

/** One action at a time, with its failure kept to show beside the button. */
export function useAction() {
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState<Failure | null>(null);
  const run = useCallback(async (work: () => Promise<void>) => {
    setBusy(true);
    setFailure(null);
    try {
      await work();
    } catch (error) {
      setFailure(asFailure(error));
    } finally {
      setBusy(false);
    }
  }, []);
  return { busy, failure, run };
}
