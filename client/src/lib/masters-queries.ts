"use client";

/**
 * React Query hooks for Masters (plan 0011). Keys live under
 * ["books", companyId] so a post/bridge invalidation refreshes balances here,
 * and a masters change refreshes the ledger pickers and reports.
 */
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";

import * as api from "@/lib/api";
import type {
  AccountGroupInput,
  AccountGroupPatch,
  MasterLedgerInput,
  MasterLedgerPatch,
  PartyInput,
  PartyPatch,
  StatementQuery,
} from "@/lib/api";
import { bookKeys, useCompanyQuery } from "@/lib/books-queries";
import { withMastersReason } from "@/lib/masters";

/** M1; `fyId` null → the server's current FY. */
export const useChartOfAccounts = (fyId: string | null) =>
  useCompanyQuery(["chart-of-accounts", fyId], () =>
    api.getChartOfAccounts(fyId)
  );

/** M2 */
export const useParties = (fyId: string | null) =>
  useCompanyQuery(["parties", fyId], () => api.listParties(fyId));

/** M7 — only once a ledger is chosen. */
export const useLedgerStatement = (
  ledgerId: string | null,
  q: StatementQuery
) =>
  useCompanyQuery(
    ["statement", ledgerId, q.fyId ?? null, q.from ?? null, q.to ?? null],
    () => api.getLedgerStatement(ledgerId!, q),
    !!ledgerId
  );

/** Any masters change: refusals come back inline; success refreshes Books. */
function useMastersMutation<I, T>(
  fn: (input: I) => Promise<T>,
  success: (input: I) => string
) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (input: I) => withMastersReason(fn(input)),
    onSuccess: (outcome, input) => {
      if (outcome.kind === "done") toast.success(success(input));
    },
    onSettled: () => qc.invalidateQueries({ queryKey: bookKeys.all }),
  });
}

export const useCreateMasterLedger = () =>
  useMastersMutation(
    (input: MasterLedgerInput) => api.createMasterLedger(input),
    (i) => `Ledger “${i.name.trim()}” created`
  );

export const useUpdateMasterLedger = () =>
  useMastersMutation(
    (i: { id: string; patch: MasterLedgerPatch }) =>
      api.updateMasterLedger(i.id, i.patch),
    (i) => (i.patch.account_group_id ? "Ledger moved" : "Ledger renamed")
  );

export const useDeleteMasterLedger = () =>
  useMastersMutation(
    (i: { id: string; name: string }) => api.deleteMasterLedger(i.id),
    (i) => `Ledger “${i.name}” deleted`
  );

export const useCreateAccountGroup = () =>
  useMastersMutation(
    (input: AccountGroupInput) => api.createAccountGroup(input),
    (i) => `Group “${i.name}” created`
  );

export const useUpdateAccountGroup = () =>
  useMastersMutation(
    (i: { id: string; patch: AccountGroupPatch }) =>
      api.updateAccountGroup(i.id, i.patch),
    (i) => (i.patch.parent_id ? "Group moved" : "Group renamed")
  );

export const useDeleteAccountGroup = () =>
  useMastersMutation(
    (i: { id: string; name: string }) => api.deleteAccountGroup(i.id),
    (i) => `Group “${i.name}” deleted`
  );

export const useCreateParty = () =>
  useMastersMutation(
    (input: PartyInput) => api.createParty(input),
    (i) => `${i.party_type === "customer" ? "Customer" : "Supplier"} “${i.name.trim()}” added`
  );

export const useUpdateParty = () =>
  useMastersMutation(
    (i: { id: string; patch: PartyPatch }) => api.updateParty(i.id, i.patch),
    () => "Party saved"
  );

export const useDeleteParty = () =>
  useMastersMutation(
    (i: { id: string; name: string }) => api.deleteParty(i.id),
    (i) => `Party “${i.name}” deleted`
  );
