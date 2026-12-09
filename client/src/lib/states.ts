/** GST state code → state name (mirrors the backend STATE_CODES). */
export const STATE_CODES: Record<string, string> = {
  "01": "Jammu & Kashmir",
  "02": "Himachal Pradesh",
  "03": "Punjab",
  "04": "Chandigarh",
  "05": "Uttarakhand",
  "06": "Haryana",
  "07": "Delhi",
  "08": "Rajasthan",
  "09": "Uttar Pradesh",
  "10": "Bihar",
  "11": "Sikkim",
  "12": "Arunachal Pradesh",
  "13": "Nagaland",
  "14": "Manipur",
  "15": "Mizoram",
  "16": "Tripura",
  "17": "Meghalaya",
  "18": "Assam",
  "19": "West Bengal",
  "20": "Jharkhand",
  "21": "Odisha",
  "22": "Chhattisgarh",
  "23": "Madhya Pradesh",
  "24": "Gujarat",
  "25": "Daman & Diu",
  "26": "Dadra & Nagar Haveli and Daman & Diu",
  "27": "Maharashtra",
  "28": "Andhra Pradesh",
  "29": "Karnataka",
  "30": "Goa",
  "31": "Lakshadweep",
  "32": "Kerala",
  "33": "Tamil Nadu",
  "34": "Puducherry",
  "35": "Andaman & Nicobar Islands",
  "36": "Telangana",
  "37": "Andhra Pradesh",
  "38": "Ladakh",
  "97": "Other Territory",
};

/**
 * By code, 01 → 38 then 97. (Object key order puts integer-like keys such as
 * "10" before "01", so the entries are sorted explicitly.)
 */
export const STATE_OPTIONS = Object.entries(STATE_CODES)
  .map(([code, name]) => ({ code, name }))
  .sort((a, b) => a.code.localeCompare(b.code));

/** For a `<Select>`: "29 · Karnataka". */
export const STATE_SELECT_OPTIONS = STATE_OPTIONS.map((s) => ({
  value: s.code,
  label: `${s.code} · ${s.name}`,
}));

/** The state a GSTIN names (its first two digits), when that is a known code. */
export function stateFromGstin(gstin: string): string | null {
  const code = gstin.trim().slice(0, 2);
  return /^\d{2}$/.test(code) && code in STATE_CODES ? code : null;
}

/** "Odisha (21)" for a known code, the bare code otherwise (same as the entry preview). */
export function placeOfSupplyLabel(code: string): string {
  const name = STATE_CODES[code];
  return name ? `${name} (${code})` : code;
}
