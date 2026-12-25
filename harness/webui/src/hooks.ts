import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from "react";

export interface Loaded<T> {
  data: T | null;
  error: string | null;
  reload: () => void;
}

/** Loads `load` for `key`, again whenever `version` moves. Old answers for another key are dropped. */
export function useLoad<T>(key: string, load: () => Promise<T>, version = 0): Loaded<T> {
  const [state, setState] = useState<{ key: string; data: T | null; error: string | null }>({
    key,
    data: null,
    error: null,
  });
  const [again, setAgain] = useState(0);
  const loader = useRef(load);
  useEffect(() => {
    loader.current = load;
  });
  useEffect(() => {
    let current = true;
    loader.current().then(
      (data) => {
        if (current) setState({ key, data, error: null });
      },
      (error: unknown) => {
        if (current)
          setState((old) => ({
            key,
            data: old.key === key ? old.data : null,
            error: error instanceof Error ? error.message : "Something went wrong. Reload the page.",
          }));
      },
    );
    return () => {
      current = false;
    };
  }, [key, version, again]);
  const reload = useCallback(() => {
    setAgain((n) => n + 1);
  }, []);
  const fresh = state.key === key;
  return { data: fresh ? state.data : null, error: fresh ? state.error : null, reload };
}

export function useMedia(query: string): boolean {
  return useSyncExternalStore(
    (changed) => {
      const list = window.matchMedia(query);
      list.addEventListener("change", changed);
      return () => {
        list.removeEventListener("change", changed);
      };
    },
    () => window.matchMedia(query).matches,
  );
}

const hashOf = () => window.location.hash.slice(1) || "/";

export function useRoute(): string {
  return useSyncExternalStore((changed) => {
    window.addEventListener("hashchange", changed);
    return () => {
      window.removeEventListener("hashchange", changed);
    };
  }, hashOf);
}

export const go = (path: string) => {
  window.location.hash = path;
};

/** Re-renders each minute, so that "today 14:05" and "now" stay true. */
export function useMinute(): void {
  const [, tick] = useState(0);
  useEffect(() => {
    const timer = window.setInterval(() => {
      tick((n) => n + 1);
    }, 60_000);
    return () => {
      window.clearInterval(timer);
    };
  }, []);
}

export const message = (e: unknown) => (e instanceof Error ? e.message : "That did not work. Try again.");

/** Sends a change, keeps the error next to where it was made. */
export function useSend(done: () => void) {
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  async function send<T>(work: () => Promise<T>): Promise<T | null> {
    setBusy(true);
    setError(null);
    try {
      const made = await work();
      done();
      return made;
    } catch (e) {
      setError(message(e));
      return null;
    } finally {
      setBusy(false);
    }
  }
  return { send, busy, error };
}
