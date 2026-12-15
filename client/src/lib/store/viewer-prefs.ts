"use client";

import { create } from "zustand";
import { createJSONStorage, persist } from "zustand/middleware";

/** Plan 0021: the reviewer's choice to hide the original in Edit OCR (remembered). */
interface ViewerPrefs {
  hideOriginal: boolean;
  setHideOriginal: (hide: boolean) => void;
}

export const useViewerPrefs = create<ViewerPrefs>()(
  persist(
    (set) => ({
      hideOriginal: false,
      setHideOriginal: (hideOriginal) => set({ hideOriginal }),
    }),
    {
      name: "lf_viewer_prefs",
      storage: createJSONStorage(() => localStorage),
      partialize: (s) => ({ hideOriginal: s.hideOriginal }),
    }
  )
);
