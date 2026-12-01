"use client";

import { create } from "zustand";

import type { EntryType } from "@/lib/api/types";

/** Ephemeral UI state (not persisted): command palette, mobile sidebar, ⚡ Quick voucher. */
interface UIState {
  /** the open Quick voucher's starting type (a new `nonce` resets the builder) */
  quickVoucher: { type: EntryType; nonce: number } | null;
  openQuickVoucher: (type?: EntryType) => void;
  closeQuickVoucher: () => void;
  paletteOpen: boolean;
  setPaletteOpen: (open: boolean) => void;
  sidebarOpen: boolean;
  setSidebarOpen: (open: boolean) => void;
}

export const useUI = create<UIState>((set) => ({
  quickVoucher: null,
  openQuickVoucher: (type = "sales") =>
    set((s) => ({
      quickVoucher: { type, nonce: (s.quickVoucher?.nonce ?? 0) + 1 },
    })),
  closeQuickVoucher: () => set({ quickVoucher: null }),
  paletteOpen: false,
  setPaletteOpen: (paletteOpen) => set({ paletteOpen }),
  sidebarOpen: false,
  setSidebarOpen: (sidebarOpen) => set({ sidebarOpen }),
}));
