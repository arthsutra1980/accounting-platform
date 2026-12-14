"use client";

import { create } from "zustand";

import type { EntryType } from "@/lib/api/types";

/** Ephemeral UI state (not persisted): command palette, mobile sidebar, nav parents, ⚡ Quick voucher, Add company. */
interface UIState {
  /** the open Quick voucher's starting type (a new `nonce` resets the builder) */
  quickVoucher: { type: EntryType; nonce: number } | null;
  openQuickVoucher: (type?: EntryType) => void;
  closeQuickVoucher: () => void;
  /** plan 0020: the Add company dialog (mounted once, in the app layout) */
  addCompanyOpen: boolean;
  setAddCompanyOpen: (open: boolean) => void;
  paletteOpen: boolean;
  setPaletteOpen: (open: boolean) => void;
  sidebarOpen: boolean;
  setSidebarOpen: (open: boolean) => void;
  /** sidebar parents the user opened or closed by hand (by label); absent = automatic */
  navOpen: Record<string, boolean | undefined>;
  setNavOpen: (label: string, open: boolean | undefined) => void;
}

export const useUI = create<UIState>((set) => ({
  quickVoucher: null,
  openQuickVoucher: (type = "sales") =>
    set((s) => ({
      quickVoucher: { type, nonce: (s.quickVoucher?.nonce ?? 0) + 1 },
    })),
  closeQuickVoucher: () => set({ quickVoucher: null }),
  addCompanyOpen: false,
  setAddCompanyOpen: (addCompanyOpen) => set({ addCompanyOpen }),
  paletteOpen: false,
  setPaletteOpen: (paletteOpen) => set({ paletteOpen }),
  sidebarOpen: false,
  setSidebarOpen: (sidebarOpen) => set({ sidebarOpen }),
  navOpen: {},
  setNavOpen: (label, open) =>
    set((s) => ({ navOpen: { ...s.navOpen, [label]: open } })),
}));
