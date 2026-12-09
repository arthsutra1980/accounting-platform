/**
 * Pure helpers for stock groups (plan 0015, ADR-0035). The server validates
 * and, on create, copies defaults itself; this file orders the tree, previews
 * those defaults in the item form and builds request bodies.
 */
import type {
  StockGroup,
  StockGroupInput,
  StockGroupPatch,
} from "@/lib/api/types";
import { CESS_PROBLEM, formatQty, isCessRate, isHsn } from "@/lib/stock";

/** G / SG name limit. */
export const GROUP_NAME_MAX = 120;

export interface StockGroupNode {
  group: StockGroup;
  depth: number;
}

/**
 * Parents before their children, keeping the server's name order among
 * siblings. A cycle or orphan is shown at root.
 */
export function stockGroupTree(groups: StockGroup[]): StockGroupNode[] {
  const ids = new Set(groups.map((g) => g.id));
  const out: StockGroupNode[] = [];
  const seen = new Set<string>();
  const walk = (group: StockGroup, depth: number) => {
    if (seen.has(group.id)) return;
    seen.add(group.id);
    out.push({ group, depth });
    for (const g of groups) if (g.parent_id === group.id) walk(g, depth + 1);
  };
  for (const g of groups)
    if (!g.parent_id || !ids.has(g.parent_id)) walk(g, 0);
  for (const g of groups) walk(g, 0);
  return out;
}

/** Indented `<option>`s in tree order. */
export const stockGroupOptions = (nodes: StockGroupNode[]) =>
  nodes.map((n) => ({
    value: n.group.id,
    label: `${"   ".repeat(n.depth)}${n.group.name}`,
  }));

/** A rate as the GST select spells it: "18.0000" → "18", "0.25" → "0.25". */
export const plainRate = (rate: string | null) =>
  rate ? formatQty(rate).replace(/,/g, "") : "";

/**
 * What a new item in this group gets (D-B1): each of HSN and GST from the
 * nearest group up the chain that has one; "" when none does.
 */
export function groupDefaults(
  groupId: string,
  groups: StockGroup[]
): { hsn_sac: string; gst_rate: string; cess_rate: string } {
  const byId = new Map(groups.map((g) => [g.id, g]));
  let hsn = "";
  let gst = "";
  let cess = "";
  for (let at = byId.get(groupId), hops = 0; at && hops < groups.length; hops++) {
    hsn ||= at.hsn_sac ?? "";
    gst ||= plainRate(at.gst_rate);
    cess ||= plainRate(at.cess_rate ?? null); // plan 0018 E-C4, like gst_rate
    at = at.parent_id ? byId.get(at.parent_id) : undefined;
  }
  return { hsn_sac: hsn, gst_rate: gst, cess_rate: cess };
}

/** The groups a group may sit under: not itself, nor anything below it. */
export function parentChoices(
  groupId: string | null,
  groups: StockGroup[]
): StockGroupNode[] {
  const nodes = stockGroupTree(groups);
  const at = nodes.findIndex((n) => n.group.id === groupId);
  if (at < 0) return nodes;
  let end = at + 1;
  while (end < nodes.length && nodes[end].depth > nodes[at].depth) end++;
  return [...nodes.slice(0, at), ...nodes.slice(end)];
}

/** Why Delete is off (mirrors SG4). */
export const deleteBlocked = (g: StockGroup) =>
  g.item_count > 0 || g.child_count > 0
    ? "Move its items and sub-groups out first"
    : null;

/** What the group form holds ("" = blank / top level). */
export interface StockGroupForm {
  name: string;
  parent_id: string;
  hsn_sac: string;
  gst_rate: string;
  /** plan 0018 E-C4: "" = not set */
  cess_rate: string;
}

export const stockGroupForm = (g?: StockGroup): StockGroupForm => ({
  name: g?.name ?? "",
  parent_id: g?.parent_id ?? "",
  hsn_sac: g?.hsn_sac ?? "",
  gst_rate: plainRate(g?.gst_rate ?? null),
  cess_rate: plainRate(g?.cess_rate ?? null),
});

export function stockGroupProblem(form: StockGroupForm): string | null {
  const name = form.name.trim();
  if (!name) return "Give the group a name.";
  if (name.length > GROUP_NAME_MAX)
    return `Keep the name to ${GROUP_NAME_MAX} characters.`;
  if (!isHsn(form.hsn_sac)) return "HSN/SAC is 4, 6 or 8 digits.";
  if (!isCessRate(form.cess_rate)) return CESS_PROBLEM;
  return null;
}

export function stockGroupInput(form: StockGroupForm): StockGroupInput {
  const input: StockGroupInput = { name: form.name.trim() };
  if (form.parent_id) input.parent_id = form.parent_id;
  if (form.hsn_sac.trim()) input.hsn_sac = form.hsn_sac.trim();
  if (form.gst_rate) input.gst_rate = form.gst_rate;
  if (form.cess_rate.trim()) input.cess_rate = form.cess_rate.trim();
  return input;
}

export function stockGroupPatch(
  original: StockGroup,
  form: StockGroupForm
): StockGroupPatch {
  const before = stockGroupForm(original);
  const patch: StockGroupPatch = {};
  const name = form.name.trim();
  if (name !== before.name) patch.name = name;
  if (form.parent_id !== before.parent_id)
    patch.parent_id = form.parent_id || null;
  const hsn = form.hsn_sac.trim();
  if (hsn !== before.hsn_sac) patch.hsn_sac = hsn || null;
  if (form.gst_rate !== before.gst_rate) patch.gst_rate = form.gst_rate || null;
  const cess = form.cess_rate.trim();
  if (cess !== before.cess_rate) patch.cess_rate = cess || null;
  return patch;
}
