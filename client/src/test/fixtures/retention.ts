import type {
  CompanyRetention,
  OrgRetention,
  RetentionPreview,
} from "@/lib/api/retention";

export const COMPANY_RETENTION: CompanyRetention = {
  years: 8,
  inherited: true,
  org_default_years: 8,
  choices: [8, 10, 12],
  short_retention_days: 30,
  grace_days: 7,
  can_edit: true,
};
export const ORG_RETENTION: OrgRetention = {
  years: 8,
  choices: [8, 10, 12],
  can_edit: true,
  following_companies: 3,
};
export const preview = (over: Partial<RetentionPreview> = {}): RetentionPreview => ({
  years_after: 8,
  lowering: false,
  eligible_count: 0,
  delete_not_before: "2026-12-22",
  ...over,
});
