"use client";

import { useCan } from "@/lib/auth/use-can";

import { ChartOfAccountsView } from "./chart-of-accounts";
import { LedgerRowActions, NewLedgerButton } from "./ledger-actions";

/** The Chart of accounts route: edit controls only for `masters:write`. */
export function ChartOfAccountsScreen() {
  const canWrite = useCan("masters:write");
  if (!canWrite) return <ChartOfAccountsView />;
  return (
    <ChartOfAccountsView
      headerActions={<NewLedgerButton />}
      renderActions={(l) => <LedgerRowActions ledger={l} />}
    />
  );
}
