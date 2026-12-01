/**
 * Pure helpers for the Settings screen (plan 0010). No balances or differences
 * are computed here — the server's K7/K8 figures are rendered as they come.
 */
import type {
  CompanyPatch,
  CompanyProfile,
  RegistrationType,
} from "@/lib/api/types";

export const REGISTRATION_TYPES: RegistrationType[] = [
  "Regular",
  "Composition",
  "Unregistered",
];

/** The editable K2 fields, as the form holds them. */
export type CompanyForm = Required<CompanyPatch>;
const FIELDS: (keyof CompanyForm)[] = [
  "name",
  "gstin",
  "state_code",
  "pan",
  "registration_type",
  "address",
  "pincode",
];

export const companyForm = (c: CompanyProfile): CompanyForm => ({
  name: c.name,
  gstin: c.gstin,
  state_code: c.state_code,
  pan: c.pan,
  registration_type: c.registration_type,
  address: c.address,
  pincode: c.pincode,
});

/**
 * The K2 body: only the keys that changed (trimmed; GSTIN/PAN upper-cased).
 * With a GSTIN the server derives the state, so `state_code` is left out.
 */
export function companyPatch(
  original: CompanyProfile,
  form: CompanyForm
): CompanyPatch {
  const clean: CompanyForm = {
    ...form,
    name: form.name.trim(),
    gstin: form.gstin.trim().toUpperCase(),
    pan: form.pan.trim().toUpperCase(),
    address: form.address.trim(),
    pincode: form.pincode.trim(),
  };
  const patch: CompanyPatch = {};
  for (const key of FIELDS)
    if (clean[key] !== original[key]) patch[key] = clean[key];
  if (clean.gstin) delete patch.state_code;
  return patch;
}
