/**
 * TEST FIXTURE ONLY — plan 0012 contract (contract_version 1) shapes. The S1,
 * S5, S6, S7 and S8 examples are copied from the plan (ids filled in). The
 * client never computes these numbers, it only renders them.
 */
import type {
  EntryPreview,
  FyCloseResult,
  OpeningStock,
  StockGroup,
  StockItemRow,
  StockList,
  StockMovements,
  Voucher,
  VoucherItemLine,
} from "@/lib/api/types";

export const UNITS = [
  "NOS", "PCS", "BOX", "SET", "PAC", "KGS", "GMS", "TON", "LTR", "MLT", "MTR",
  "CMS", "SQM", "SQF", "BAG", "BTL", "CAN", "DOZ", "PRS", "ROL", "OTH",
];

/** S1 example row, verbatim. */
export const S1_MONITOR: StockItemRow = {
  id: "si-monitor",
  name: "LED Monitor 24in",
  unit: "NOS",
  hsn_sac: "8528",
  gst_rate: "18",
  reorder_level: "5.000",
  open_qty: "10.000",
  open_value: "90000.00",
  pur_qty: "20.000",
  pur_value: "190000.00",
  sold_qty: "18.000",
  close_qty: "12.000",
  avg_cost: "9333.3333",
  close_value: "112000.00",
  status: "ok",
  can_edit_unit: false,
  can_delete: false,
  group_id: null,
  group_name: null,
};

/** S1 example, verbatim. */
export const S1_STOCK: { stock: StockList } = {
  stock: {
    fy_id: "fy-1",
    fy_label: "FY 2026-27",
    as_of: "2026-04-30",
    units: UNITS,
    items: [S1_MONITOR],
    totals: {
      open_value: "90000.00",
      pur_value: "190000.00",
      close_value: "112000.00",
    },
    negative_count: 0,
  },
};

/** An unused item: unit editable, deletable, low against its reorder level. */
export const S1_KEYBOARD: StockItemRow = {
  id: "si-kbd",
  name: "Wireless Keyboard",
  unit: "PCS",
  hsn_sac: null,
  gst_rate: "0.25",
  reorder_level: "50.000",
  open_qty: "0.000",
  open_value: "0.00",
  pur_qty: "0.000",
  pur_value: "0.00",
  sold_qty: "0.000",
  close_qty: "0.000",
  avg_cost: null,
  close_value: "0.00",
  status: "low",
  can_edit_unit: true,
  can_delete: true,
  group_id: null,
  group_name: null,
};

/** A negative item (V1: sold 15 more than on hand). */
export const S1_NEGATIVE: StockItemRow = {
  ...S1_MONITOR,
  id: "si-neg",
  name: "Gel Pen Box",
  hsn_sac: "9608",
  sold_qty: "33.000",
  close_qty: "-3.000",
  close_value: "0.00",
  status: "negative",
};

export const S1_WITH_NEGATIVE: { stock: StockList } = {
  stock: {
    ...S1_STOCK.stock,
    items: [S1_NEGATIVE, S1_MONITOR, S1_KEYBOARD],
    negative_count: 1,
  },
};

export const S1_EMPTY: { stock: StockList } = {
  stock: {
    ...S1_STOCK.stock,
    items: [],
    totals: { open_value: "0.00", pur_value: "0.00", close_value: "0.00" },
    negative_count: 0,
  },
};

/** S6 example, verbatim. */
export const S6_OPENING: { opening_stock: OpeningStock } = {
  opening_stock: {
    fy_id: "fy-1",
    fy_label: "FY 2026-27",
    editable: true,
    reason_not_editable: null,
    lines: [
      {
        stock_item_id: "si-monitor",
        name: "LED Monitor 24in",
        unit: "NOS",
        qty: "10.000",
        value: "90000.00",
        rate: "9000.0000",
      },
    ],
    total_value: "90000.00",
  },
};

export const S6_LOCKED: OpeningStock = {
  ...S6_OPENING.opening_stock,
  editable: false,
  reason_not_editable: "FY 2026-27 is closed; its opening balances are fixed.",
};

export const S6_EMPTY: OpeningStock = {
  ...S6_OPENING.opening_stock,
  lines: [],
  total_value: "0.00",
};

/** S7 example (+ a contra row), verbatim. */
export const S7_MOVEMENTS: { movements: StockMovements } = {
  movements: {
    item: { id: "si-monitor", name: "LED Monitor 24in", unit: "NOS" },
    fy_id: "fy-1",
    from: "2026-04-01",
    to: "2027-03-31",
    opening_qty: "10.000",
    rows: [
      {
        date: "2026-04-05",
        voucher_id: "v-p1",
        voucher_number: "P0001",
        voucher_type: "Purchase",
        party: "Bharat Components",
        qty_in: "20.000",
        qty_out: "0.000",
        value: "190000.00",
        is_contra: false,
        balance_qty: "30.000",
      },
      {
        date: "2026-04-20",
        voucher_id: "v-s1",
        voucher_number: "S0001",
        voucher_type: "Sales",
        party: "Acme Traders",
        qty_in: "0.000",
        qty_out: "18.000",
        value: "216000.00",
        is_contra: false,
        balance_qty: "12.000",
      },
      {
        date: "2026-04-25",
        voucher_id: "v-s2",
        voucher_number: "S0002",
        voucher_type: "Sales",
        party: "Acme Traders",
        qty_in: "0.000",
        qty_out: "15.000",
        value: "180000.00",
        is_contra: false,
        balance_qty: "-3.000",
      },
      {
        date: "2026-04-25",
        voucher_id: "v-s2c",
        voucher_number: "S0003",
        voucher_type: "Sales",
        party: "Acme Traders",
        qty_in: "15.000",
        qty_out: "0.000",
        value: "-180000.00",
        is_contra: true,
        balance_qty: "12.000",
      },
    ],
    closing_qty: "12.000",
  },
};

export const S7_EMPTY: StockMovements = {
  ...S7_MOVEMENTS.movements,
  opening_qty: "0.000",
  rows: [],
  closing_qty: "0.000",
};

// ——— S5: the multi-rate sales fixture (both executors) ——————————————

export const S5_ITEM_A: StockItemRow = {
  ...S1_MONITOR,
  id: "si-a",
  name: "Item A",
  gst_rate: "18",
};
export const S5_ITEM_B: StockItemRow = {
  ...S1_KEYBOARD,
  id: "si-b",
  name: "Item B",
  unit: "NOS",
  gst_rate: "5",
};

/** Sales intra, A 2 × 500.00 @18, B 3 × 333.33 @5 → total 2230.00. */
export const S5_PREVIEW: EntryPreview = {
  type: "sales",
  voucher_type_id: "vt-sales",
  voucher_type_name: "Sales",
  date: "2026-04-30",
  lines: [
    { ledger_id: "l-acme", ledger_name: "Acme Traders", role: "party", debit: "2230.00", credit: "0.00", will_create: false },
    { ledger_id: "l-sales5", ledger_name: "Sales GST 5%", role: "nominal", debit: "0.00", credit: "999.99", will_create: false },
    { ledger_id: "l-sales", ledger_name: "Sales GST 18%", role: "nominal", debit: "0.00", credit: "1000.00", will_create: false },
    { ledger_id: "l-cgst", ledger_name: "Output CGST", role: "tax", debit: "0.00", credit: "115.00", will_create: false },
    { ledger_id: "l-sgst", ledger_name: "Output SGST", role: "tax", debit: "0.00", credit: "115.00", will_create: false },
    { ledger_id: "l-ro", ledger_name: "Round Off", role: "round_off", debit: "0.00", credit: "0.01", will_create: false },
  ],
  total_debit: "2230.00",
  total_credit: "2230.00",
  balanced: true,
  tax: {
    split: "cgst_sgst",
    cgst: "115.00",
    sgst: "115.00",
    igst: "0.00",
    round_off: "0.01",
    invoice_total: "2230.00",
  },
  note: "",
  balance_checks: [],
  items: [
    { line_no: 1, stock_item_id: "si-a", name: "Item A", unit: "NOS", qty: "2.000", rate: "500.0000", taxable_value: "1000.00", gst_rate: "18", cgst: "90.00", sgst: "90.00", igst: "0.00" },
    { line_no: 2, stock_item_id: "si-b", name: "Item B", unit: "NOS", qty: "3.000", rate: "333.3300", taxable_value: "999.99", gst_rate: "5", cgst: "25.00", sgst: "25.00", igst: "0.00" },
  ],
  stock_checks: [
    { stock_item_id: "si-a", name: "Item A", qty_before: "3.000", qty_after: "1.000", status: "ok", message: "" },
    { stock_item_id: "si-b", name: "Item B", qty_before: "1.000", qty_after: "-2.000", status: "warn", message: "Item B would be 2 NOS below zero after this sale." },
  ],
};

/** The inter-state variant: IGST 180.00 + 50.00. */
export const S5_PREVIEW_INTER: EntryPreview = {
  ...S5_PREVIEW,
  lines: [
    { ledger_id: "l-acme", ledger_name: "Acme Traders", role: "party", debit: "2230.00", credit: "0.00", will_create: false },
    { ledger_id: "l-sales5", ledger_name: "Sales GST 5%", role: "nominal", debit: "0.00", credit: "999.99", will_create: false },
    { ledger_id: "l-sales", ledger_name: "Sales GST 18%", role: "nominal", debit: "0.00", credit: "1000.00", will_create: false },
    { ledger_id: "l-igst", ledger_name: "Output IGST", role: "tax", debit: "0.00", credit: "230.00", will_create: false },
    { ledger_id: "l-ro", ledger_name: "Round Off", role: "round_off", debit: "0.00", credit: "0.01", will_create: false },
  ],
  tax: { split: "igst", cgst: "0.00", sgst: "0.00", igst: "230.00", round_off: "0.01", invoice_total: "2230.00" },
  items: [
    { line_no: 1, stock_item_id: "si-a", name: "Item A", unit: "NOS", qty: "2.000", rate: "500.0000", taxable_value: "1000.00", gst_rate: "18", cgst: "0.00", sgst: "0.00", igst: "180.00" },
    { line_no: 2, stock_item_id: "si-b", name: "Item B", unit: "NOS", qty: "3.000", rate: "333.3300", taxable_value: "999.99", gst_rate: "5", cgst: "0.00", sgst: "0.00", igst: "50.00" },
  ],
};

// ——— S8 ———————————————————————————————————————————————————————————

export const S8_ITEMS: VoucherItemLine[] = [
  { line_no: 1, stock_item_id: "si-monitor", name: "LED Monitor 24in", qty: "20.000", unit: "NOS", rate: "9500.0000", value: "190000.00", gst_rate: "18", is_contra: false },
];

export const S8_CONTRA_ITEMS: VoucherItemLine[] = [
  { ...S8_ITEMS[0], qty: "-20.000", value: "-190000.00", is_contra: true },
];

export const S8_PURCHASE: Voucher = {
  id: "v-p1",
  fy_id: "fy-1",
  voucher_type_id: "vt-purchase",
  number: "P0001",
  date: "2026-04-05",
  status: "posted",
  narration: null,
  source: "manual",
  source_document_id: null,
  source_item_key: null,
  cancelled_by_voucher_id: null,
  reverses_voucher_id: null,
  reversal_voucher_id: null,
  posted_by: "u-1",
  posted_at: "2026-04-05T10:00:00Z",
  lines: [],
  items: S8_ITEMS,
};

/** S8 close response example. */
export const S8_CLOSE: FyCloseResult = {
  opening_voucher: null,
  stock: {
    carried_value: "112000.00",
    retained_earnings_adjustment: "22000.00",
    not_carried: [
      { stock_item_id: "si-neg", name: "Gel Pen Box", close_qty: "-3.000" },
    ],
  },
};

/** Plan 0015 SG1: Steel (7216 / 18) with two sub-groups, and an empty group. */
export const SG1_GROUPS: StockGroup[] = [
  { id: "sg-bars", parent_id: "sg-steel", name: "Bars", hsn_sac: null, gst_rate: null, item_count: 0, child_count: 1 },
  { id: "sg-flat", parent_id: "sg-bars", name: "Flat bars", hsn_sac: "7214", gst_rate: null, item_count: 0, child_count: 0 },
  { id: "sg-misc", parent_id: null, name: "Misc", hsn_sac: null, gst_rate: null, item_count: 0, child_count: 0 },
  { id: "sg-steel", parent_id: null, name: "Steel", hsn_sac: "7216", gst_rate: "12", item_count: 1, child_count: 1 },
];
