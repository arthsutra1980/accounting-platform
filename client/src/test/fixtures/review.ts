/** The exception set of the operator's UTKAL AUTO.pdf (plan 0019). */
import type { Exception_ } from "@/lib/api/types";

export const utkalExceptions: Exception_[] = [
  {
    code: "COMPANY_NOT_ON_INVOICE",
    severity: "error",
    message:
      "Your company's GSTIN (21AAACN1234A1Z5) isn't on this invoice (it shows 27AAAPZ1234C1ZV). It may belong to another company. Upload it under the right company, or, if it really is yours, set Sale or Purchase in Edit OCR.",
  },
  {
    code: "INVALID_PLACE_OF_SUPPLY",
    severity: "error",
    message: "Place of Supply is invalid or not specified: missing.",
  },
  {
    code: "TAXABILITY_UNDETERMINED",
    severity: "error",
    message:
      "Taxability Type / nature of transaction could not be determined (missing state codes). Set Place of Supply & party state before import.",
  },
  {
    code: "NO_LINE_ITEMS",
    severity: "warning",
    message: "No line items were detected; review the invoice manually.",
  },
  {
    code: "INCOMPLETE_GSTR_PARTY_DETAILS",
    severity: "warning",
    message:
      "Supplier Pincode not found on the invoice. The voucher will import, but GSTR-1/3B will report it as Uncertain until this is filled in.",
  },
  {
    code: "TOTAL_MISMATCH",
    severity: "warning",
    message:
      "Printed invoice total 2690.0 differs from computed taxable+GST 0.0 by 2690.0. Round-off kept as 0.0; verify quantities/rates.",
  },
  {
    code: "GST_MISMATCH",
    severity: "warning",
    message:
      "Printed GST 410.4 differs from taxable x rate 0.0 by 410.4. Computed value used; verify rates and taxable values.",
  },
];
