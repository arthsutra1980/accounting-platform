/**
 * Dev-only in-memory mock of the plan 0021 endpoints (AC1, AC3–AC6). Mirrors
 * the frozen contract, including the 409 `confirm_lower`. Lowering reports 3
 * eligible originals so the confirm flow can be tried by hand.
 */
import { ApiError } from "./errors";
import type {
  CompanyRetention,
  ConfirmLower,
  OrgRetention,
  OriginalResult,
  RetentionPreview,
  RetentionYears,
} from "./retention";

const CHOICES = [8, 10, 12];
const ELIGIBLE_WHEN_LOWERING = 3;
const GRACE_DAYS = 7;

interface State {
  org: number;
  company: number | null; // null = follows the org
  following: number;
}
let state: State = { org: 8, company: null, following: 3 };

const effective = (s: State = state) => s.company ?? s.org;

export function mockDeleteNotBefore(now = new Date()): string {
  const d = new Date(now.getTime() + GRACE_DAYS * 86_400_000);
  return d.toISOString().slice(0, 10);
}
function longDate(iso: string) {
  return new Date(`${iso}T00:00:00Z`).toLocaleDateString("en-GB", {
    day: "numeric",
    month: "short",
    year: "numeric",
    timeZone: "UTC",
  });
}

const companyView = (): CompanyRetention => ({
  years: effective(),
  inherited: state.company === null,
  org_default_years: state.org,
  choices: CHOICES,
  short_retention_days: 30,
  grace_days: GRACE_DAYS,
  can_edit: true,
});
const orgView = (): OrgRetention => ({
  years: state.org,
  choices: CHOICES,
  can_edit: true,
  following_companies: state.following,
});

function validate(years: unknown, allowNull: boolean) {
  if (years === null && allowNull) return;
  if (!CHOICES.includes(years as number))
    throw new ApiError(
      "Choose 8, 10 or 12 years, or the organization default.",
      422
    );
}
function preview(after: number, before: number): RetentionPreview {
  const lowering = after < before;
  return {
    years_after: after,
    lowering,
    eligible_count: lowering ? ELIGIBLE_WHEN_LOWERING : 0,
    delete_not_before: mockDeleteNotBefore(),
  };
}
function guard(p: RetentionPreview, confirm?: number) {
  if (p.lowering && p.eligible_count > 0 && confirm !== p.eligible_count) {
    const detail: ConfirmLower = {
      code: "confirm_lower",
      eligible_count: p.eligible_count,
      delete_not_before: p.delete_not_before,
      message: `${p.eligible_count} stored originals would become eligible for deletion on or after ${longDate(p.delete_not_before)}. Confirm to continue.`,
    };
    throw new ApiError(detail.message, 409, detail);
  }
}

const PIXEL =
  "data:image/svg+xml;utf8," +
  encodeURIComponent(
    `<svg xmlns="http://www.w3.org/2000/svg" width="600" height="800"><rect width="600" height="800" fill="#fff" stroke="#999"/><text x="40" y="80" font-size="28" font-family="sans-serif">Sample original</text></svg>`
  );

export const retentionMock = {
  reset() {
    state = { org: 8, company: null, following: 3 };
  },
  async original(_docId: string): Promise<OriginalResult> {
    void _docId;
    return {
      kind: "ok",
      url: PIXEL,
      content_type: "image/jpeg",
      filename: "sample.jpg",
      byte_size: null,
      expires_in: 300,
    };
  },
  async getCompany() {
    return companyView();
  },
  async previewCompany(years: RetentionYears | null) {
    validate(years, true);
    return preview(years ?? state.org, effective());
  },
  async patchCompany(years: RetentionYears | null, confirm?: number) {
    validate(years, true);
    if (years === state.company) return companyView();
    guard(preview(years ?? state.org, effective()), confirm);
    state.company = years;
    return companyView();
  },
  async getOrg() {
    return orgView();
  },
  async previewOrg(years: RetentionYears) {
    validate(years, false);
    return preview(years, state.org);
  },
  async patchOrg(years: RetentionYears, confirm?: number) {
    validate(years, false);
    if (years === state.org) return orgView();
    guard(preview(years, state.org), confirm);
    state.org = years;
    return orgView();
  },
};
