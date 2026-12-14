"use client";

/**
 * Unsaved-changes guard for the inbox's in-panel OCR editor (plan 0008 FE3b).
 * One prompt, asked on Back, on picking another document and on leaving the
 * page (refresh/close via `beforeunload`, in-app links via a click guard: the
 * App Router has no navigation events to hook).
 */
import { useCallback, useEffect, useState } from "react";

export const DISCARD_PROMPT =
  "Discard changes? Your OCR corrections haven't been saved.";

export const confirmDiscard = () => window.confirm(DISCARD_PROMPT);

/** Warn before the page is left while `dirty`. */
export function useLeaveGuard(dirty: boolean) {
  useEffect(() => {
    if (!dirty) return;
    const onUnload = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = ""; // older browsers need it set to show the prompt
    };
    const onClick = (e: MouseEvent) => {
      if (e.defaultPrevented || e.button !== 0) return;
      if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return; // new tab
      const a = (e.target as Element | null)?.closest?.("a[href]");
      if (!(a instanceof HTMLAnchorElement) || a.target === "_blank") return;
      const to = new URL(a.href, window.location.href);
      const here = window.location;
      if (to.origin !== here.origin) return; // beforeunload covers it
      if (to.pathname === here.pathname && to.search === here.search) return;
      if (!confirmDiscard()) {
        e.preventDefault();
        e.stopPropagation();
      }
    };
    window.addEventListener("beforeunload", onUnload);
    // capture: runs before next/link's own click handler
    document.addEventListener("click", onClick, true);
    return () => {
      window.removeEventListener("beforeunload", onUnload);
      document.removeEventListener("click", onClick, true);
    };
  }, [dirty]);
}

/**
 * The inbox's selected document, behind the guard: while the editor has
 * unsaved changes, picking another document asks first. A change of `scope`
 * (the active company) drops the selection (D-013).
 */
export function useGuardedSelection(scope: string | null = null) {
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [dirty, setDirty] = useState(false);
  const [selectedIn, setSelectedIn] = useState(scope);
  if (selectedIn !== scope) {
    setSelectedIn(scope);
    setSelectedId(null);
    setDirty(false);
  }
  useLeaveGuard(dirty);

  const select = useCallback(
    (id: string, current?: string | null) => {
      if (id === (current ?? selectedId)) return;
      if (dirty && !confirmDiscard()) return;
      setDirty(false);
      setSelectedId(id);
    },
    [dirty, selectedId]
  );

  return { selectedId, setSelectedId, select, dirty, setDirty };
}
