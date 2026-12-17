"use client";

/**
 * Plan 0023 AC7/AC8: the platform's storage settings, usage per org and company,
 * and each company's limit. Nothing about the cap is fixed here.
 */
import { Fragment, useState } from "react";
import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import { ChevronRight, HardDrive, Pencil, Settings2 } from "lucide-react";
import { toast } from "sonner";

import {
  Avatar,
  EmptyState,
  PageTitle,
  Pager,
  bodyRow,
  card,
  control,
  count,
  headRow,
  shortDate,
  td,
  th,
} from "@/components/admin/parts";
import { Dialog, Notice, Panel, ReadRow } from "@/components/settings/parts";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import * as api from "@/lib/api/admin";
import { formatBytes, gbText, gbToBytes, percentUsed } from "@/lib/storage";
import { cn } from "@/lib/utils";

const SOURCE: Record<api.LimitSource, string> = {
  company_custom: "Custom",
  company_unlimited: "Unlimited",
  platform_default: "Default",
  none: "No limit",
};
const limitText = (bytes: number | null) => (bytes === null ? "No limit" : formatBytes(bytes));
const FLOOR_HINT = "Enter at least 100 MB (0.098 GB).";

export function StorageScreen() {
  const [page, setPage] = useState(1);
  const [open, setOpen] = useState<Set<string>>(new Set());
  const [editing, setEditing] = useState<api.AdminStorageCompany | null>(null);
  const settings = useQuery({
    queryKey: ["admin", "storage-settings"],
    queryFn: api.getStorageSettings,
  });
  const usage = useQuery({
    queryKey: ["admin", "storage", page],
    queryFn: () => api.listStorage(page),
    placeholderData: keepPreviousData,
  });
  const data = usage.data;

  const toggle = (id: string) =>
    setOpen((s) => {
      const next = new Set(s);
      if (!next.delete(id)) next.add(id);
      return next;
    });

  return (
    <>
      <PageTitle
        title="Storage"
        description="Stored invoice originals per organization and company. Companies follow the platform default limit unless you give them their own."
      />
      {settings.isPending && <Skeleton className="h-36 w-full" />}
      {settings.data && <SettingsCard settings={settings.data} />}
      {usage.isPending && <Skeleton className="h-40 w-full" />}
      {data && (
        <>
          <div className={card}>
            <table className="w-full text-[13.5px]">
              <thead>
                <tr className={headRow}>
                  <th className={th}>Organization</th>
                  <th className={th}>Companies</th>
                  <th className={th}>Documents</th>
                  <th className={th}>Used</th>
                  <th className={`${th} text-right`}>
                    <span className="sr-only">Expand</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {data.items.length === 0 && (
                  <EmptyState colSpan={5} icon={HardDrive} title="No organizations yet." />
                )}
                {data.items.map((o) => (
                  <Fragment key={o.org_id}>
                    <tr
                      className={cn(bodyRow, "cursor-pointer transition-colors hover:bg-brand-subtle/40")}
                      onClick={(e) => {
                        if (!(e.target as HTMLElement).closest("button")) toggle(o.org_id);
                      }}
                    >
                      <td className={td}>
                        <div className="flex items-center gap-3">
                          <Avatar name={o.name} kind="org" />
                          <span className="font-medium">{o.name}</span>
                        </div>
                      </td>
                      <td className={td}>{o.companies.length}</td>
                      <td className={td}>{o.documents_stored}</td>
                      <td className={`${td} font-medium`}>{formatBytes(o.used_bytes)}</td>
                      <td className={`${td} text-right`}>
                        <Button
                          size="sm"
                          variant="outline"
                          aria-expanded={open.has(o.org_id)}
                          aria-label={`${o.name} companies`}
                          onClick={() => toggle(o.org_id)}
                        >
                          {open.has(o.org_id) ? "Hide companies" : "Show companies"}
                          <ChevronRight
                            className={cn("size-4 transition-transform", open.has(o.org_id) && "rotate-90")}
                          />
                        </Button>
                      </td>
                    </tr>
                    {open.has(o.org_id) && (
                      <tr className={bodyRow}>
                        <td colSpan={5} className="bg-surface-2/70 px-4 py-2">
                          {o.companies.length === 0 ? (
                            <p className="py-2 text-muted">No companies.</p>
                          ) : (
                            <ul className="divide-y divide-line-soft">
                              {o.companies.map((c) => (
                                <CompanyRow key={c.company_id} company={c} onChange={setEditing} />
                              ))}
                            </ul>
                          )}
                        </td>
                      </tr>
                    )}
                  </Fragment>
                ))}
              </tbody>
            </table>
          </div>
          <Pager total={data.total} page={data.page} pageSize={data.page_size} onPage={setPage} />
        </>
      )}
      {editing && (
        <LimitDialog
          company={editing}
          // undefined until the settings have loaded
          defaultLimit={settings.data?.default_limit_bytes}
          onClose={() => setEditing(null)}
        />
      )}
    </>
  );
}

function CompanyRow({
  company: c,
  onChange,
}: {
  company: api.AdminStorageCompany;
  onChange: (c: api.AdminStorageCompany) => void;
}) {
  const limit = c.effective_limit_bytes;
  const percent = percentUsed(c.used_bytes, limit);
  return (
    <li data-company={c.company_id} className="flex flex-wrap items-center gap-3 py-2.5">
      <div className="min-w-40 flex-1">
        <div className="font-medium">{c.name}</div>
        <div className="text-[12px] text-muted">
          {count(c.retention_years, "year")} retention · {count(c.documents_stored, "document")}
        </div>
      </div>
      <div className="min-w-48 flex-1">
        <div className="text-[13px]">
          {formatBytes(c.used_bytes)}
          {limit !== null && ` of ${formatBytes(limit)} · ${percent}%`}
        </div>
        {percent !== null && (
          <div
            role="progressbar"
            aria-label={`${c.name} storage used`}
            aria-valuenow={Math.min(percent, 100)}
            aria-valuemin={0}
            aria-valuemax={100}
            className="mt-1 h-1.5 overflow-hidden rounded-full bg-surface-muted"
          >
            <div
              className={cn("h-full", percent >= 100 ? "bg-danger-fg" : "bg-brand")}
              style={{ width: `${Math.min(percent, 100)}%` }}
            />
          </div>
        )}
      </div>
      <span
        className={cn(
          "rounded-full px-2.5 py-0.5 text-[11px] font-semibold",
          c.limit_source === "company_custom" || c.limit_source === "company_unlimited"
            ? "bg-brand-subtle text-brand-subtle-fg"
            : "bg-surface-muted text-muted"
        )}
      >
        {SOURCE[c.limit_source]}
      </span>
      <Button size="sm" variant="outline" onClick={() => onChange(c)}>
        <Pencil className="size-3.5" />
        Change limit
      </Button>
    </li>
  );
}

function SettingsCard({ settings }: { settings: api.StorageSettings }) {
  const [editing, setEditing] = useState(false);
  return (
    <Panel
      title={
        <span className="inline-flex items-center gap-2">
          <Settings2 className="size-4 text-brand" /> Storage settings
        </span>
      }
      aside={
        <Button size="sm" variant="outline" onClick={() => setEditing(true)}>
          <Pencil className="size-3.5" />
          Edit
        </Button>
      }
    >
      <ReadRow label="Default limit per company" value={limitText(settings.default_limit_bytes)} />
      <ReadRow label="Warning threshold" value={`${settings.warn_percent}%`} />
      {settings.updated_at && (
        <p className="pt-2 text-[12px] text-muted">
          Changed {shortDate(settings.updated_at)}
          {settings.updated_by_email && ` by ${settings.updated_by_email}`}
        </p>
      )}
      {editing && <SettingsDialog settings={settings} onClose={() => setEditing(false)} />}
    </Panel>
  );
}

/** Save through the dialog; the server's refusal stays inside it. */
function useSave(done: string, onClose: () => void) {
  const qc = useQueryClient();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function save(action: () => Promise<unknown>) {
    setBusy(true);
    setError(null);
    try {
      await action();
      toast.success(done);
      // effective limits, the audit list and the company banner all follow
      void qc.invalidateQueries({ queryKey: ["admin"] });
      void qc.invalidateQueries({ queryKey: ["company-storage"] });
      onClose();
    } catch (err) {
      setError(api.adminErrorMessage(err));
      setBusy(false);
    }
  }
  return { busy, error, save };
}

const validReason = (r: string) => r.trim().length >= 5 && r.trim().length <= 500;

function ReasonField({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  return (
    <label className="block">
      <span className="text-[12px] font-medium text-muted">Reason (5–500 characters)</span>
      <textarea
        name="reason"
        rows={2}
        maxLength={500}
        required
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className={cn(control, "mt-1.5 w-full")}
      />
    </label>
  );
}

function Choice({
  name,
  value,
  current,
  onPick,
  children,
}: {
  name: string;
  value: string;
  current: string;
  onPick: (v: string) => void;
  children: React.ReactNode;
}) {
  return (
    <label className="flex items-center gap-2 text-[13.5px]">
      <input
        type="radio"
        name={name}
        value={value}
        checked={current === value}
        onChange={() => onPick(value)}
      />
      {children}
    </label>
  );
}

function GbInput({
  value,
  onChange,
  invalid,
}: {
  value: string;
  onChange: (v: string) => void;
  invalid: boolean;
}) {
  return (
    <div className="pl-6">
      <input
        name="gb"
        inputMode="decimal"
        aria-label="Limit in GB"
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className={cn(control, "w-32")}
      />{" "}
      <span className="text-[13px] text-muted">GB</span>
      {invalid && value && <p className="mt-1 text-[12px] text-danger-fg">{FLOOR_HINT}</p>}
    </div>
  );
}

/** The typed GB as bytes; untouched text keeps the exact stored byte count. */
function useGb(stored: number | null) {
  const initial = stored === null ? "" : gbText(stored);
  const [text, setText] = useState(initial);
  const bytes = stored !== null && text === initial ? stored : gbToBytes(text);
  return { text, setText, bytes };
}

function SettingsDialog({
  settings,
  onClose,
}: {
  settings: api.StorageSettings;
  onClose: () => void;
}) {
  const current = settings.default_limit_bytes;
  const [kind, setKind] = useState(current === null ? "none" : "limit");
  const gb = useGb(current);
  const [warn, setWarn] = useState(String(settings.warn_percent));
  const [reason, setReason] = useState("");
  const { busy, error, save } = useSave("Storage settings saved.", onClose);

  const next = kind === "none" ? null : gb.bytes;
  const warnValue = Number(warn);
  const warnOk = Number.isInteger(warnValue) && warnValue >= 50 && warnValue <= 99;
  const limitOk = kind === "none" || gb.bytes !== null;
  const changes = {
    ...(next !== current && { default_limit_bytes: next }),
    ...(warnValue !== settings.warn_percent && { warn_percent: warnValue }),
  };

  return (
    <Dialog
      title="Edit storage settings"
      confirmLabel="Save settings"
      onConfirm={() =>
        void save(() => api.updateStorageSettings({ ...changes, reason: reason.trim() }))
      }
      onClose={onClose}
      busy={busy}
      error={error}
      disabled={!limitOk || !warnOk || !validReason(reason) || Object.keys(changes).length === 0}
    >
      <fieldset className="space-y-1.5">
        <legend className="mb-1 text-[12px] font-medium text-muted">
          Default limit per company
        </legend>
        <Choice name="kind" value="none" current={kind} onPick={setKind}>
          No limit
        </Choice>
        <Choice name="kind" value="limit" current={kind} onPick={setKind}>
          Set a limit
        </Choice>
        {kind === "limit" && (
          <GbInput value={gb.text} onChange={gb.setText} invalid={gb.bytes === null} />
        )}
      </fieldset>
      <label className="block">
        <span className="text-[12px] font-medium text-muted">Warning threshold (50–99%)</span>
        <input
          name="warn"
          inputMode="numeric"
          value={warn}
          onChange={(e) => setWarn(e.target.value)}
          className={cn(control, "mt-1.5 block w-24")}
        />
      </label>
      <ReasonField value={reason} onChange={setReason} />
    </Dialog>
  );
}

function LimitDialog({
  company,
  defaultLimit,
  onClose,
}: {
  company: api.AdminStorageCompany;
  defaultLimit: number | null | undefined;
  onClose: () => void;
}) {
  const [mode, setMode] = useState<string>(company.limit_mode);
  const gb = useGb(company.limit_bytes);
  const [reason, setReason] = useState("");
  const { busy, error, save } = useSave("Storage limit changed.", onClose);

  const next = mode === "custom" ? gb.bytes : mode === "default" ? (defaultLimit ?? null) : null;
  const changed =
    mode !== company.limit_mode || (mode === "custom" && gb.bytes !== company.limit_bytes);
  const below = next !== null && next < company.used_bytes;

  function confirm() {
    void save(() =>
      api.setStorageLimit(company.company_id, {
        mode: mode as api.LimitMode,
        ...(mode === "custom" && { limit_bytes: gb.bytes! }),
        reason: reason.trim(),
      })
    );
  }

  return (
    <Dialog
      title={`Change limit for ${company.name}`}
      confirmLabel="Change limit"
      onConfirm={confirm}
      onClose={onClose}
      busy={busy}
      error={error}
      disabled={!changed || (mode === "custom" && gb.bytes === null) || !validReason(reason)}
    >
      <p className="text-[13px] text-muted">Now using {formatBytes(company.used_bytes)}.</p>
      <fieldset className="space-y-1.5">
        <legend className="sr-only">Limit</legend>
        <Choice name="mode" value="default" current={mode} onPick={setMode}>
          Use platform default
          {defaultLimit !== undefined && ` (${limitText(defaultLimit)})`}
        </Choice>
        <Choice name="mode" value="custom" current={mode} onPick={setMode}>
          Custom (GB)
        </Choice>
        {mode === "custom" && (
          <GbInput value={gb.text} onChange={gb.setText} invalid={gb.bytes === null} />
        )}
        <Choice name="mode" value="unlimited" current={mode} onPick={setMode}>
          Unlimited
        </Choice>
      </fieldset>
      {below && (
        <Notice tone="warn">
          This is below current usage. Uploads stay blocked until usage drops.
        </Notice>
      )}
      <ReasonField value={reason} onChange={setReason} />
    </Dialog>
  );
}
