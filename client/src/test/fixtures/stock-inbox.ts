/**
 * TEST FIXTURE ONLY — plan 0012b contract (contract_version 1) shapes, copied
 * from the plan's JSON (ids filled in). The client only renders these.
 */
import type {
  DocumentInvoice,
  LineStock,
  StockMapping,
} from "@/lib/api/types";
import { documentInvoice } from "@/test/fixtures/inbox";

/** T1 `stock` example, verbatim. */
export const T1_STOCK: LineStock = {
  status: "matched",
  via: "mapping",
  description_key: "ms angle 40x40",
  stock_item_id: "si-angle",
  stock_item_name: "MS Angle 40x40",
  stock_item_unit: "KGS",
  mapping_id: "map-1",
  mapping_party_id: null,
  can_add_mapping: false,
  can_change_mapping: true,
  message: null,
};

export const lineStockOf = (over: Partial<LineStock> = {}): LineStock => ({
  ...T1_STOCK,
  ...over,
});

export const NEEDS_ITEM: LineStock = lineStockOf({
  status: "needs_item",
  via: null,
  stock_item_id: null,
  stock_item_name: null,
  stock_item_unit: null,
  mapping_id: null,
  can_add_mapping: true,
  can_change_mapping: false,
  message: "No item matches this line yet",
});

/** An invoice whose single line carries the given T1 `stock`. */
export const stockInvoice = (
  stock: LineStock | null,
  over: Partial<DocumentInvoice> = {}
): DocumentInvoice => {
  const base = documentInvoice();
  return {
    ...base,
    party_id: "p-acme",
    has_live_draft: false,
    items: [{ ...base.items[0], description: "MS ANGLE 40 X 40", stock }],
    ...over,
  };
};

/** T5 row, verbatim. */
export const T5_ROW: StockMapping = {
  id: "map-1",
  description_key: "angle iron 40mm",
  party_id: null,
  party_name: null,
  stock_item_id: "si-angle",
  stock_item_name: "MS Angle 40x40",
  updated_at: "2026-12-02T10:00:00Z",
  updated_by_name: "Ravi",
  created_by_name: "Ravi",
  source_document_id: "d1",
};

export const T5_PARTY_NOT_STOCK: StockMapping = {
  ...T5_ROW,
  id: "map-2",
  description_key: "service charges",
  party_id: "p-bharat",
  party_name: "Bharat Steel",
  stock_item_id: null,
  stock_item_name: null,
};
