/**
 * The Add company form's rules (plan 0020 AC1), for instant feedback and for
 * the body it sends. The server decides; this mirrors it.
 */
import type { CreateCompanyInput } from "@/lib/api/auth-types";
import type { GstFilingFrequency } from "@/lib/api/types";
import { cleanGstin } from "@/lib/masters";
import { STATE_CODES, stateFromGstin } from "@/lib/states";

const GSTIN_RE = /^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][0-9A-Z]Z[0-9A-Z]$/;
const PAN_RE = /^[A-Z]{5}[0-9]{4}[A-Z]$/;
const GSTIN_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ";

/** The 15th character a GSTIN's first 14 call for. */
function checkCharacter(first14: string): string {
  let factor = 2;
  let total = 0;
  for (let i = first14.length - 1; i >= 0; i--) {
    const product = factor * GSTIN_CHARS.indexOf(first14[i]);
    total += Math.floor(product / 36) + (product % 36);
    factor = factor === 2 ? 1 : 2;
  }
  return GSTIN_CHARS[(36 - (total % 36)) % 36];
}

/** What is wrong with a cleaned, non-blank GSTIN, or null. */
export function gstinProblem(gstin: string): string | null {
  if (gstin.length !== 15)
    return `GSTIN length is ${gstin.length}, expected 15.`;
  if (!GSTIN_RE.test(gstin)) return "GSTIN format is invalid.";
  if (!(gstin.slice(0, 2) in STATE_CODES))
    return `GSTIN state code '${gstin.slice(0, 2)}' is invalid.`;
  if (checkCharacter(gstin.slice(0, 14)) !== gstin[14])
    return "GSTIN checksum digit is invalid.";
  return null;
}

/** Current Indian financial year start (1 April). */
export function defaultFyStart(now = new Date()): string {
  const year = now.getMonth() >= 3 ? now.getFullYear() : now.getFullYear() - 1;
  return `${year}-04-01`;
}

/** What the form holds. `null` = the user hasn't chosen: follow the GSTIN. */
export interface NewCompanyForm {
  name: string;
  gstin: string;
  /** picked by hand; used only without a GSTIN */
  state_code: string;
  pan: string | null;
  /** used only with a GSTIN */
  registration: "Regular" | "Composition";
  gst_filing_frequency: GstFilingFrequency;
  stock_enabled: boolean;
  fy_start: string;
}

export const newCompanyForm = (): NewCompanyForm => ({
  name: "",
  gstin: "",
  state_code: "",
  pan: null,
  registration: "Regular",
  gst_filing_frequency: "monthly",
  stock_enabled: true,
  fy_start: defaultFyStart(),
});

/** The PAN inside a GSTIN (characters 3–12), once enough of it is typed. */
function panFromGstin(gstin: string): string {
  const pan = gstin.slice(2, 12);
  return PAN_RE.test(pan) ? pan : "";
}

/** What the form shows and sends, after the GSTIN has had its say. */
export function resolveNewCompany(form: NewCompanyForm) {
  const gstin = cleanGstin(form.gstin);
  return {
    gstin,
    state_code: gstin ? (stateFromGstin(gstin) ?? "") : form.state_code,
    pan: form.pan ?? panFromGstin(gstin),
    registration_type: gstin ? form.registration : ("Unregistered" as const),
  };
}

export function toCreateInput(form: NewCompanyForm): CreateCompanyInput {
  const r = resolveNewCompany(form);
  return {
    name: form.name.trim(),
    ...r,
    pan: r.pan.trim().toUpperCase(),
    gst_filing_frequency: r.gstin ? form.gst_filing_frequency : "monthly",
    stock_enabled: form.stock_enabled,
    fy_start: form.fy_start,
  };
}

/** The first problem to fix before sending, or null. */
export function newCompanyProblem(input: CreateCompanyInput): string | null {
  if (!input.name) return "The company needs a name.";
  if (input.gstin) {
    const problem = gstinProblem(input.gstin);
    if (problem) return problem;
  } else if (!input.state_code) {
    return "Choose the company's state — there is no GSTIN to read it from.";
  }
  if (input.pan) {
    if (!PAN_RE.test(input.pan)) return "PAN is not valid (AAAAA0000A).";
    if (input.gstin && input.pan !== input.gstin.slice(2, 12))
      return "PAN does not match the GSTIN (characters 3–12).";
  }
  return null;
}
