"use client";

import { toast } from "sonner";

import { useAuth } from "@/lib/auth/auth-context";
import { useUI } from "@/lib/store/ui";

import { AddCompanyDialog } from "./add-company-dialog";

/**
 * The one Add company dialog, opened from the sidebar switcher and Settings ›
 * Companies. Mounted in the app layout: the sidebar is transformed, so a
 * `fixed` modal inside it would be boxed into it.
 */
export function AddCompanyHost() {
  const open = useUI((s) => s.addCompanyOpen);
  const setOpen = useUI((s) => s.setAddCompanyOpen);
  const { activeOrg, refetchMe } = useAuth();
  if (!open || !activeOrg) return null;

  return (
    <AddCompanyDialog
      orgId={activeOrg.id}
      onClose={() => setOpen(false)}
      // the server already moved the session to the new company
      onCreated={async (_, name) => {
        await refetchMe();
        toast.success(`Switched to ${name}`);
      }}
    />
  );
}
