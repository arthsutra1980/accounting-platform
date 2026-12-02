"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";

import type { EntryType } from "@/lib/api/types";
import { useCan } from "@/lib/auth/use-can";
import { STOCK_HREF } from "@/lib/stock";
import { useStockEnabled } from "@/lib/stock-queries";
import { useUI } from "@/lib/store/ui";

function isTyping(target: EventTarget | null): boolean {
  const el = target as HTMLElement | null;
  if (!el) return false;
  const tag = el.tagName;
  return (
    tag === "INPUT" ||
    tag === "TEXTAREA" ||
    tag === "SELECT" ||
    el.isContentEditable
  );
}

/** F-keys from the approved mockup's SHORTCUTS (plan 0009 FE6). */
const QUICK_KEYS: Record<string, EntryType> = {
  F8: "sales",
  F9: "purchase",
  F6: "receipt",
  F5: "payment",
};

export type ShortcutAction =
  { kind: "quick"; type: EntryType } | { kind: "go"; href: string };

/**
 * What a key does, or null. Entry shortcuts need `vouchers:write`; nothing
 * fires while the user is typing in a field or holds a modifier.
 */
export function shortcutAction(
  e: Pick<KeyboardEvent, "key" | "metaKey" | "ctrlKey" | "altKey" | "target"> &
    Partial<Pick<KeyboardEvent, "shiftKey" | "code">>,
  canWrite: boolean,
  stockOn = false
): ShortcutAction | null {
  if (e.metaKey || e.ctrlKey || e.altKey) return null;
  if (isTyping(e.target)) return null;
  // Shift+6 = Stock items (mockup SHORTCUTS); "^" on a US layout
  if (e.shiftKey && (e.code === "Digit6" || e.key === "^"))
    return stockOn ? { kind: "go", href: STOCK_HREF } : null;
  if (canWrite && QUICK_KEYS[e.key])
    return { kind: "quick", type: QUICK_KEYS[e.key] };
  if (canWrite && e.key === "F7")
    return { kind: "go", href: "/books/new-entry" };
  const k = e.key.toLowerCase();
  if (k === "s") return { kind: "go", href: "/invoices/new" };
  if (k === "r") return { kind: "go", href: "/invoices" };
  return null;
}

/**
 * Global shortcuts: s = new document, r = inbox; F8/F9/F6/F5 = ⚡ Quick
 * voucher (Sale/Purchase/Receipt/Payment), F7 = New entry page, Shift+6 =
 * Stock items (when stock is on).
 */
export function useGlobalShortcuts() {
  const router = useRouter();
  const canWrite = useCan("vouchers:write");
  const stockOn = useStockEnabled() === true;
  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (useUI.getState().paletteOpen) return;
      const action = shortcutAction(e, canWrite, stockOn);
      if (!action) return;
      e.preventDefault(); // F5 would reload the page, F7 toggle caret browsing
      if (action.kind === "quick")
        useUI.getState().openQuickVoucher(action.type);
      else {
        useUI.getState().closeQuickVoucher();
        router.push(action.href);
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [router, canWrite, stockOn]);
}
