"use client";

import { useState } from "react";

import { Field, FIELD, Select } from "@/components/entry/fields";
import { Dialog } from "@/components/settings/parts";
import type { AccountGroup } from "@/lib/api/types";
import { moveTargets, NATURE_LABEL } from "@/lib/masters";
import {
  useCreateAccountGroup,
  useDeleteAccountGroup,
  useUpdateAccountGroup,
} from "@/lib/masters-queries";

/** G2: 1–128 characters after trimming. */
const GROUP_NAME_MAX = 128;

function NameField({
  value,
  onChange,
}: {
  value: string;
  onChange: (v: string) => void;
}) {
  return (
    <Field label="Name">
      <input
        name="groupName"
        autoFocus
        value={value}
        maxLength={GROUP_NAME_MAX}
        onChange={(e) => onChange(e.target.value)}
        className={FIELD}
      />
    </Field>
  );
}

/** G2: the parent is the row it was opened from; nature is the parent's. */
export function NewSubGroupDialog({
  parent,
  onClose,
}: {
  parent: AccountGroup;
  onClose: () => void;
}) {
  const create = useCreateAccountGroup();
  const [name, setName] = useState("");
  const [error, setError] = useState<string | null>(null);

  function confirm() {
    const next = name.trim();
    if (!next) return setError("Give the group a name.");
    setError(null);
    create.mutate(
      { name: next, parent_id: parent.id },
      { onSuccess: (o) => (o.kind === "refused" ? setError(o.message) : onClose()) }
    );
  }

  return (
    <Dialog
      title={`New sub-group under ${parent.name}`}
      confirmLabel="Create group"
      onConfirm={confirm}
      onClose={onClose}
      busy={create.isPending}
      error={error}
    >
      <NameField value={name} onChange={setName} />
      <p className="text-[13px] text-muted">
        Nature:{" "}
        <b className="text-fg">{NATURE_LABEL[parent.nature] ?? parent.nature}</b>
        , the same as {parent.name}.
      </p>
    </Dialog>
  );
}

export function RenameGroupDialog({
  group,
  onClose,
}: {
  group: AccountGroup;
  onClose: () => void;
}) {
  const update = useUpdateAccountGroup();
  const [name, setName] = useState(group.name);
  const [error, setError] = useState<string | null>(null);

  function confirm() {
    const next = name.trim();
    if (!next) return setError("Give the group a name.");
    if (next === group.name) return onClose();
    setError(null);
    update.mutate(
      { id: group.id, patch: { name: next } },
      { onSuccess: (o) => (o.kind === "refused" ? setError(o.message) : onClose()) }
    );
  }

  return (
    <Dialog
      title={`Rename ${group.name}`}
      confirmLabel="Rename"
      onConfirm={confirm}
      onClose={onClose}
      busy={update.isPending}
      error={error}
    >
      <NameField value={name} onChange={setName} />
    </Dialog>
  );
}

export function MoveGroupDialog({
  group,
  groups,
  onClose,
}: {
  group: AccountGroup;
  groups: AccountGroup[];
  onClose: () => void;
}) {
  const update = useUpdateAccountGroup();
  const [parentId, setParentId] = useState("");
  const [error, setError] = useState<string | null>(null);
  const parent = groups.find((g) => g.id === group.parent_id);
  const options = moveTargets(group, groups).map((o) => ({
    value: o.group.id,
    label: `${"   ".repeat(o.depth)}${o.group.name} · ${
      NATURE_LABEL[o.group.nature] ?? o.group.nature
    }`,
  }));

  function confirm() {
    if (!parentId) return setError("Choose the group to move it under.");
    setError(null);
    update.mutate(
      { id: group.id, patch: { parent_id: parentId } },
      { onSuccess: (o) => (o.kind === "refused" ? setError(o.message) : onClose()) }
    );
  }

  return (
    <Dialog
      title={`Move ${group.name}`}
      confirmLabel="Move"
      onConfirm={confirm}
      onClose={onClose}
      busy={update.isPending}
      error={error}
    >
      <p className="text-[13px] text-muted">
        {parent && (
          <>
            Now under <b className="text-fg">{parent.name}</b>.{" "}
          </>
        )}
        The group and its sub-groups take the new parent&apos;s nature.
      </p>
      <Field label="Move under">
        <Select
          name="parentId"
          value={parentId}
          onChange={setParentId}
          placeholder="Select a group…"
          options={options}
        />
      </Field>
    </Dialog>
  );
}

export function DeleteGroupDialog({
  group,
  onClose,
}: {
  group: AccountGroup;
  onClose: () => void;
}) {
  const del = useDeleteAccountGroup();
  const [error, setError] = useState<string | null>(null);
  return (
    <Dialog
      title={`Delete ${group.name}?`}
      confirmLabel="Delete group"
      confirmTone="danger"
      onConfirm={() =>
        del.mutate(
          { id: group.id, name: group.name },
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
        It has no ledgers or sub-groups. This can&apos;t be undone.
      </p>
    </Dialog>
  );
}
