"use client";

import Link from "next/link";
import { useState } from "react";
import { ArrowRightLeft, Pencil, Plus, Trash2 } from "lucide-react";

import { Field, FIELD, Select } from "@/components/entry/fields";
import { Dialog, Notice } from "@/components/settings/parts";
import { Button } from "@/components/ui/button";
import type { ChartLedger } from "@/lib/api/types";
import { useAccountGroups } from "@/lib/books-queries";
import {
  groupTree,
  groupWarning,
  isPartySubgroup,
  NATURE_LABEL,
} from "@/lib/masters";
import {
  useCreateMasterLedger,
  useDeleteMasterLedger,
  useUpdateMasterLedger,
} from "@/lib/masters-queries";

const PARTIES_HREF = "/masters/parties";

/**
 * C2 groups as indented options with their nature ("Cash-in-Hand · Asset").
 * The party-only sub-groups are left out (ADR-0036; M3/M4 refuse them).
 */
function useGroupOptions(exclude?: string) {
  const groups = useAccountGroups();
  const all = groups.data ?? [];
  const options = groupTree(all)
    .filter((o) => o.group.id !== exclude && !isPartySubgroup(o.group))
    .map((o) => ({
      value: o.group.id,
      label: `${"   ".repeat(o.depth)}${o.group.name} · ${
        NATURE_LABEL[o.group.nature] ?? o.group.nature
      }`,
    }));
  return { groups: all, options, loading: groups.isLoading };
}

function GroupNote({ groupId, groups }: { groupId: string; groups: Parameters<typeof groupWarning>[1] }) {
  const note = groupId ? groupWarning(groupId, groups) : null;
  return note ? <Notice tone="warn">{note}</Notice> : null;
}

const cleanName = (s: string) => s.trim();

// ——— ＋ New ledger (M3) ——————————————————————————————————————————————

export function NewLedgerButton() {
  const [open, setOpen] = useState(false);
  return (
    <>
      <Button size="sm" onClick={() => setOpen(true)}>
        <Plus className="size-4" /> New ledger
      </Button>
      {open && <NewLedgerDialog onClose={() => setOpen(false)} />}
    </>
  );
}

export function NewLedgerDialog({ onClose }: { onClose: () => void }) {
  const create = useCreateMasterLedger();
  const { groups, options } = useGroupOptions();
  const [name, setName] = useState("");
  const [groupId, setGroupId] = useState("");
  const [error, setError] = useState<string | null>(null);

  function confirm() {
    if (!cleanName(name)) return setError("Give the ledger a name.");
    if (!groupId) return setError("Choose the group it belongs to.");
    setError(null);
    create.mutate(
      { name: cleanName(name), account_group_id: groupId },
      {
        onSuccess: (o) => (o.kind === "refused" ? setError(o.message) : onClose()),
      }
    );
  }

  return (
    <Dialog
      title="New ledger"
      confirmLabel="Create ledger"
      onConfirm={confirm}
      onClose={onClose}
      busy={create.isPending}
      error={error}
    >
      <Field label="Name">
        <input
          name="ledgerName"
          autoFocus
          value={name}
          maxLength={120}
          onChange={(e) => setName(e.target.value)}
          className={FIELD}
        />
      </Field>
      <Field label="Group">
        <Select
          name="groupId"
          value={groupId}
          onChange={setGroupId}
          placeholder="Select a group…"
          options={options}
        />
      </Field>
      <GroupNote groupId={groupId} groups={groups} />
      <p className="text-[12.5px] text-muted">
        Customer or supplier?{" "}
        <Link href={PARTIES_HREF} className="font-medium text-brand hover:underline">
          Add a party
        </Link>{" "}
        instead, so it gets a GSTIN and state.
      </p>
    </Dialog>
  );
}

// ——— per-row actions (M4 rename/move, M8 delete) ——————————————————————

type Open = null | "rename" | "move" | "delete";

const ICON_BTN =
  "inline-flex items-center gap-1 rounded-md px-2 py-1 text-[12.5px] font-medium text-muted hover:bg-surface-muted hover:text-fg";

/**
 * Only what the server's M1 flags allow: party ledgers are edited from
 * Parties; Move only while `can_move`, Delete only while `can_delete`.
 */
export function LedgerRowActions({ ledger }: { ledger: ChartLedger }) {
  const [open, setOpen] = useState<Open>(null);
  const close = () => setOpen(null);

  if (ledger.party_id)
    return (
      <Link href={PARTIES_HREF} className={ICON_BTN}>
        Edit in Parties
      </Link>
    );

  return (
    <span className="inline-flex items-center justify-end gap-0.5">
      {ledger.can_rename && (
        <button
          type="button"
          className={ICON_BTN}
          aria-label={`Rename ${ledger.name}`}
          onClick={() => setOpen("rename")}
        >
          <Pencil className="size-3.5" /> Rename
        </button>
      )}
      {ledger.can_move && (
        <button
          type="button"
          className={ICON_BTN}
          aria-label={`Move ${ledger.name}`}
          onClick={() => setOpen("move")}
        >
          <ArrowRightLeft className="size-3.5" /> Move
        </button>
      )}
      {ledger.can_delete && (
        <button
          type="button"
          className={`${ICON_BTN} hover:text-danger-fg`}
          aria-label={`Delete ${ledger.name}`}
          onClick={() => setOpen("delete")}
        >
          <Trash2 className="size-3.5" /> Delete
        </button>
      )}
      {open === "rename" && <RenameDialog ledger={ledger} onClose={close} />}
      {open === "move" && <MoveDialog ledger={ledger} onClose={close} />}
      {open === "delete" && <DeleteDialog ledger={ledger} onClose={close} />}
    </span>
  );
}

function RenameDialog({
  ledger,
  onClose,
}: {
  ledger: ChartLedger;
  onClose: () => void;
}) {
  const update = useUpdateMasterLedger();
  const [name, setName] = useState(ledger.name);
  const [error, setError] = useState<string | null>(null);

  function confirm() {
    const next = cleanName(name);
    if (!next) return setError("Give the ledger a name.");
    if (next === ledger.name) return onClose();
    setError(null);
    update.mutate(
      { id: ledger.id, patch: { name: next } },
      { onSuccess: (o) => (o.kind === "refused" ? setError(o.message) : onClose()) }
    );
  }

  return (
    <Dialog
      title={`Rename ${ledger.name}`}
      confirmLabel="Rename"
      onConfirm={confirm}
      onClose={onClose}
      busy={update.isPending}
      error={error}
    >
      <Field label="Name">
        <input
          name="ledgerName"
          autoFocus
          value={name}
          maxLength={120}
          onChange={(e) => setName(e.target.value)}
          className={FIELD}
        />
      </Field>
    </Dialog>
  );
}

function MoveDialog({
  ledger,
  onClose,
}: {
  ledger: ChartLedger;
  onClose: () => void;
}) {
  const update = useUpdateMasterLedger();
  const { groups, options } = useGroupOptions(ledger.account_group_id);
  const [groupId, setGroupId] = useState("");
  const [error, setError] = useState<string | null>(null);

  function confirm() {
    if (!groupId) return setError("Choose the group to move it to.");
    setError(null);
    update.mutate(
      { id: ledger.id, patch: { account_group_id: groupId } },
      { onSuccess: (o) => (o.kind === "refused" ? setError(o.message) : onClose()) }
    );
  }

  return (
    <Dialog
      title={`Move ${ledger.name}`}
      confirmLabel="Move"
      onConfirm={confirm}
      onClose={onClose}
      busy={update.isPending}
      error={error}
    >
      <p className="text-[13px] text-muted">
        Now under <b className="text-fg">{ledger.group_name}</b>. A ledger can
        move only while nothing has been posted to it.
      </p>
      <Field label="Move to group">
        <Select
          name="groupId"
          value={groupId}
          onChange={setGroupId}
          placeholder="Select a group…"
          options={options}
        />
      </Field>
      <GroupNote groupId={groupId} groups={groups} />
    </Dialog>
  );
}

function DeleteDialog({
  ledger,
  onClose,
}: {
  ledger: ChartLedger;
  onClose: () => void;
}) {
  const del = useDeleteMasterLedger();
  const [error, setError] = useState<string | null>(null);
  return (
    <Dialog
      title={`Delete ${ledger.name}?`}
      confirmLabel="Delete ledger"
      confirmTone="danger"
      onConfirm={() =>
        del.mutate(
          { id: ledger.id, name: ledger.name },
          {
            onSuccess: (o) =>
              o.kind === "refused" ? setError(o.message) : onClose(),
          }
        )
      }
      onClose={onClose}
      busy={del.isPending}
      error={error}
    >
      <p className="text-[13px] text-muted">
        It has never been used, so it can be removed. This can&apos;t be undone.
      </p>
    </Dialog>
  );
}
