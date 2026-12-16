"use client";

import { useSyncExternalStore } from "react";

const QUERY = "(min-width: 1024px)"; // Tailwind `lg`

function subscribe(onChange: () => void) {
  if (typeof window === "undefined" || !window.matchMedia) return () => {};
  const m = window.matchMedia(QUERY);
  m.addEventListener("change", onChange);
  return () => m.removeEventListener("change", onChange);
}

/**
 * Whether the viewport is `lg` or wider. A JS check (not CSS) so only one
 * viewer is mounted: two would each fetch the file and load pdf.js.
 */
export function useIsLg(): boolean {
  return useSyncExternalStore(
    subscribe,
    () => (window.matchMedia ? window.matchMedia(QUERY).matches : true),
    () => true
  );
}
