"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Loader2, Save } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { Field, Select } from "@/components/entry/fields";
import { Button } from "@/components/ui/button";
import { ApiError } from "@/lib/api/errors";
import {
  confirmLowerOf,
  getCompanyRetention,
  getOrgRetention,
  patchCompanyRetention,
  patchOrgRetention,
  previewCompanyRetention,
  previewOrgRetention,
  type CompanyRetention,
  type OrgRetention,
  type RetentionPreview,
  type RetentionYears,
} from "@/lib/api/retention";
import { useAuth } from "@/lib/auth/auth-context";
import { canManageRetention } from "@/lib/auth/permissions";
import { formatLongDate } from "@/lib/retention";

import { Notice, Panel, ReadRow, Dialog } from "./parts";

export const RETENTION_HELP =
  "Invoices that became vouchers are kept for this long after the end of their financial year. Discarded, duplicate and failed uploads are deleted after 30 days.";
const READ_ONLY = "Only an organization owner or admin can change this.";

const FOLLOW = "default";
const yearsLabel = (n: number) => `${n} years`;

/** A server refusal as a toast: its curated detail when it has one (403). */
function failToast(e: unknown) {
  const detail = e instanceof ApiError ? e.detail : undefined;
  toast.error(
    typeof detail === "string"
      ? detail
      : e instanceof Error
        ? e.message
        : "Couldn't save the retention setting."
  );
}

interface Pending {
  years: RetentionYears | null;
  eligible_count: number;
  delete_not_before: string;
}

/**
 * The shared save flow (AC4/AC5/AC6): preview first; lowering asks for a
 * confirmation that carries the count back as `confirm_eligible_count`; a 409
 * `confirm_lower` (the count moved) re-shows the dialog with the new count.
 */
function useRetentionSave<R>({
  preview,
  patch,
  onSaved,
}: {
  preview: (years: RetentionYears | null) => Promise<RetentionPreview>;
  patch: (years: RetentionYears | null, confirm?: number) => Promise<R>;
  onSaved: (result: R, years: RetentionYears | null) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [pending, setPending] = useState<Pending | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function commit(years: RetentionYears | null, confirm?: number) {
    setBusy(true);
    try {
      const result = await patch(years, confirm);
      setPending(null);
      setError(null);
      onSaved(result, years);
    } catch (e) {
      const c = confirmLowerOf(e);
      if (c) {
        setPending({
          years,
          eligible_count: c.eligible_count,
          delete_not_before: c.delete_not_before,
        });
        setError(null);
      } else if (pending) {
        setError(e instanceof Error ? e.message : "Couldn't save.");
      } else failToast(e);
    } finally {
      setBusy(false);
    }
  }

  async function request(years: RetentionYears | null) {
    setBusy(true);
    try {
      const p = await preview(years);
      if (p.lowering) {
        setPending({
          years,
          eligible_count: p.eligible_count,
          delete_not_before: p.delete_not_before,
        });
        setBusy(false);
        return;
      }
    } catch (e) {
      setBusy(false);
      failToast(e);
      return;
    }
    await commit(years);
  }

  return {
    busy,
    pending,
    error,
    request,
    confirm: () =>
      pending && commit(pending.years, pending.eligible_count),
    cancel: () => {
      setPending(null);
      setError(null);
    },
  };
}

function ConfirmLowerDialog({
  pending,
  busy,
  error,
  onConfirm,
  onClose,
}: {
  pending: Pending;
  busy: boolean;
  error: string | null;
  onConfirm: () => void;
  onClose: () => void;
}) {
  const n = pending.eligible_count;
  const when = formatLongDate(pending.delete_not_before);
  return (
    <Dialog
      title="Lower retention?"
      confirmLabel="Lower retention"
      confirmTone="danger"
      onConfirm={onConfirm}
      onClose={onClose}
      busy={busy}
      error={error}
    >
      {n > 0 ? (
        <p className="text-[13.5px] text-fg">
          {n} stored {n === 1 ? "original" : "originals"} will become eligible
          for deletion. They&rsquo;ll be deleted on or after {when}. This
          can&rsquo;t be undone after that.
        </p>
      ) : (
        <p className="text-[13.5px] text-fg">
          No stored originals are affected today. Invoices are kept for the
          shorter period from now on; any that become eligible are deleted on or
          after {when}. This can&rsquo;t be undone after that.
        </p>
      )}
    </Dialog>
  );
}

/** Settings › Company › Document retention (plan 0021 FE5, AC3–AC5). */
export function RetentionCard() {
  const { activeCompany } = useAuth();
  const companyId = activeCompany?.id ?? null;
  const qc = useQueryClient();
  const q = useQuery({
    queryKey: ["company-retention", companyId],
    queryFn: getCompanyRetention,
    enabled: !!companyId,
  });
  // undefined = untouched (show the saved value)
  const [choice, setChoice] = useState<string | undefined>(undefined);
  const save = useRetentionSave<CompanyRetention>({
    preview: previewCompanyRetention,
    patch: patchCompanyRetention,
    onSaved: (result, years) => {
      qc.setQueryData(["company-retention", companyId], result);
      void qc.invalidateQueries({ queryKey: ["documents"] });
      setChoice(undefined);
      toast.success(
        years === null
          ? `Retention follows the organization default (${yearsLabel(result.years)})`
          : `Retention set to ${yearsLabel(result.years)}`
      );
    },
  });

  if (q.isError)
    return (
      <Panel title="Document retention" className="max-w-2xl">
        <Notice tone="bad">Couldn&rsquo;t load the retention setting.</Notice>
      </Panel>
    );
  if (!q.data) return null;
  const d = q.data;
  const saved = d.inherited ? FOLLOW : String(d.years);
  const value = choice ?? saved;
  const options = [
    {
      value: FOLLOW,
      label: `Organization default (${yearsLabel(d.org_default_years)})`,
    },
    ...d.choices.map((y) => ({ value: String(y), label: yearsLabel(y) })),
  ];
  const label =
    options.find((o) => o.value === saved)?.label ?? yearsLabel(d.years);

  return (
    <>
      <Panel title="Document retention" className="max-w-2xl">
        {d.can_edit ? (
          <form
            className="flex flex-wrap items-end gap-3"
            onSubmit={(e) => {
              e.preventDefault();
              if (value === saved || save.busy) return;
              void save.request(
                value === FOLLOW ? null : (Number(value) as RetentionYears)
              );
            }}
          >
            <Field label="Keep invoice originals for" className="w-64">
              <Select
                name="document_retention"
                value={value}
                onChange={setChoice}
                options={options}
                disabled={save.busy}
              />
            </Field>
            <Button
              type="submit"
              size="sm"
              disabled={value === saved || save.busy}
            >
              {save.busy && !save.pending ? (
                <Loader2 className="size-4 animate-spin" />
              ) : (
                <Save className="size-3.5" />
              )}
              Save
            </Button>
          </form>
        ) : (
          <>
            <ReadRow label="Keep invoice originals for" value={label} />
            <p className="pt-2 text-[13px] text-muted">{READ_ONLY}</p>
          </>
        )}
        <p className="pt-3 text-[13px] text-muted">{RETENTION_HELP}</p>
      </Panel>
      {save.pending && (
        <ConfirmLowerDialog
          pending={save.pending}
          busy={save.busy}
          error={save.error}
          onConfirm={save.confirm}
          onClose={save.cancel}
        />
      )}
    </>
  );
}

/** Settings › Companies › default for companies that follow the org (FE6, AC6). */
export function OrgRetentionDefault() {
  const { activeOrg } = useAuth();
  const orgId = activeOrg?.id ?? null;
  const qc = useQueryClient();
  const q = useQuery({
    queryKey: ["org-retention", orgId],
    queryFn: () => getOrgRetention(orgId as string),
    enabled: !!orgId,
  });
  const save = useRetentionSave<OrgRetention>({
    preview: (y) => previewOrgRetention(orgId as string, y as RetentionYears),
    patch: (y, c) => patchOrgRetention(orgId as string, y as RetentionYears, c),
    onSaved: (result) => {
      qc.setQueryData(["org-retention", orgId], result);
      // companies that follow the org may now show another effective value
      void qc.invalidateQueries({ queryKey: ["company-retention"] });
      void qc.invalidateQueries({ queryKey: ["documents"] });
      toast.success(`Organization default set to ${yearsLabel(result.years)}`);
    },
  });

  if (!q.data) return null;
  const d = q.data;
  const editable = d.can_edit && canManageRetention(activeOrg);
  // a lowering waits in the dialog: show the value it would set
  const value = String(save.pending?.years ?? d.years);
  const follows =
    d.following_companies === 1
      ? "1 company follows it"
      : `${d.following_companies} companies follow it`;

  return (
    <>
      <Panel title="Document retention" className="mb-4">
        <div className="flex flex-wrap items-end gap-3">
          <Field label="Default retention for companies that follow the organization">
            {editable ? (
              <Select
                name="org_document_retention"
                value={value}
                onChange={(v) => {
                  if (v !== String(d.years) && !save.busy)
                    void save.request(Number(v) as RetentionYears);
                }}
                options={d.choices.map((y) => ({
                  value: String(y),
                  label: yearsLabel(y),
                }))}
                disabled={save.busy}
              />
            ) : (
              <span className="block py-2 text-[13.5px] font-medium">
                {yearsLabel(d.years)}
              </span>
            )}
          </Field>
          <span className="pb-2 text-[13px] text-muted">({follows})</span>
        </div>
        {!editable && <p className="pt-2 text-[13px] text-muted">{READ_ONLY}</p>}
        <p className="pt-2 text-[13px] text-muted">{RETENTION_HELP}</p>
      </Panel>
      {save.pending && (
        <ConfirmLowerDialog
          pending={save.pending}
          busy={save.busy}
          error={save.error}
          onConfirm={save.confirm}
          onClose={save.cancel}
        />
      )}
    </>
  );
}
