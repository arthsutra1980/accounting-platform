"use client";

import { Pencil } from "lucide-react";

import { ErrorPanel, TableSkeleton } from "@/components/books/page-parts";
import { Button } from "@/components/ui/button";
import { useCan } from "@/lib/auth/use-can";
import { useCompany } from "@/lib/books-queries";
import { STATE_CODES } from "@/lib/states";

import { Panel, ReadRow } from "./parts";

export function CompanyTab() {
  const company = useCompany();
  const canEdit = useCan("org:manage");

  if (company.isError)
    return (
      <Panel>
        <ErrorPanel what="the company" onRetry={() => company.refetch()} />
      </Panel>
    );
  if (!company.data) return <TableSkeleton rows={6} />;
  const c = company.data.company;
  return (
    <Panel
      title="Company profile"
      className="max-w-2xl"
      aside={
        canEdit ? (
          <Button size="sm" variant="outline">
            <Pencil className="size-3.5" /> Edit
          </Button>
        ) : null
      }
    >
      <ReadRow label="Name" value={c.name} />
      <ReadRow label="GSTIN" value={c.gstin} />
      <ReadRow
        label="State"
        value={
          c.state_code
            ? `${c.state_code} · ${STATE_CODES[c.state_code] ?? ""}`
            : ""
        }
      />
      <ReadRow label="PAN" value={c.pan} />
      <ReadRow label="Registration" value={c.registration_type} />
      <ReadRow label="Address" value={c.address} />
      <ReadRow label="PIN code" value={c.pincode} />
    </Panel>
  );
}
