"use client";

/**
 * Suspend (reason required, 5–500, shown to the person) and reactivate (reason
 * optional). The server's refusal stays inside the dialog.
 */
import { useState } from "react";

import { control } from "@/components/admin/parts";
import { Dialog } from "@/components/settings/parts";
import { adminErrorMessage } from "@/lib/api/admin";
import { cn } from "@/lib/utils";

export function ReasonDialog({
  title,
  impact,
  confirmLabel,
  required,
  onConfirm,
  onClose,
}: {
  title: string;
  impact?: string;
  confirmLabel: string;
  /** suspend: a 5–500 character reason */
  required?: boolean;
  onConfirm: (reason: string) => Promise<void>;
  onClose: () => void;
}) {
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const trimmed = reason.trim();
  const invalid = required && (trimmed.length < 5 || trimmed.length > 500);

  async function confirm() {
    setBusy(true);
    setError(null);
    try {
      await onConfirm(trimmed);
      onClose();
    } catch (err) {
      setError(adminErrorMessage(err));
      setBusy(false);
    }
  }

  return (
    <Dialog
      title={title}
      confirmLabel={confirmLabel}
      confirmTone={required ? "danger" : "primary"}
      onConfirm={confirm}
      onClose={onClose}
      busy={busy}
      disabled={invalid}
      error={error}
    >
      {impact && <p className="text-[13.5px]">{impact}</p>}
      <label className="block">
        <span className="text-[12px] font-medium text-muted">
          {required ? "Reason (5–500 characters)" : "Reason (optional)"}
        </span>
        <textarea
          name="reason"
          autoFocus
          rows={3}
          maxLength={500}
          required={required}
          value={reason}
          onChange={(e) => setReason(e.target.value)}
          className={cn(control, "mt-1.5 w-full")}
        />
      </label>
      {required && <p className="text-[12px] text-muted">The user(s) will see this reason.</p>}
    </Dialog>
  );
}
