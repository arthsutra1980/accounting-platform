"use client";

import type { StockItemRow } from "@/lib/api/types";

// FE3 fills these in (S2/S3/S4 dialogs + the S6 opening stock editor).
type Close = { onClose: () => void };
const none = () => null;
export const NewStockItemDialog: (p: Close) => null = none;
export const EditStockItemDialog: (p: Close & { item: StockItemRow }) => null = none;
export const DeleteStockItemDialog: (p: Close & { item: StockItemRow }) => null = none;
export const OpeningStockDialog: (p: Close) => null = none;
