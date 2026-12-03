"use client";

import { useEffect, useRef, useState } from "react";

export const SEARCH_DEBOUNCE_MS = 300;

/**
 * A search box over a URL value: `push` gets the trimmed text once typing has
 * paused. A `q` that changes from outside (Clear, back button) replaces the
 * text; the echo of our own push never overwrites what is being typed.
 */
export function useSearchText(q: string, push: (q: string) => void) {
  const [state, setState] = useState({ text: q, seen: q, sent: [] as string[] });
  if (q !== state.seen) {
    const echo = state.sent.indexOf(q);
    setState(
      echo >= 0
        ? { ...state, seen: q, sent: state.sent.slice(echo + 1) }
        : { text: q, seen: q, sent: [] }
    );
  }

  // the latest `push`, so a pause never writes back older filters
  const latest = useRef(push);
  useEffect(() => {
    latest.current = push;
  });

  const next = state.text.trim();
  const asked = state.sent.at(-1) ?? state.seen;
  useEffect(() => {
    if (next === asked) return;
    const t = setTimeout(() => {
      setState((s) => ({ ...s, sent: [...s.sent, next] }));
      latest.current(next);
    }, SEARCH_DEBOUNCE_MS);
    return () => clearTimeout(t);
  }, [next, asked]);

  return [
    state.text,
    (text: string) => setState((s) => ({ ...s, text })),
  ] as const;
}
