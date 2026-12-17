"use client";

import { useParams } from "next/navigation";

import { OrgDetail } from "@/components/admin/orgs";

export default function AdminOrgPage() {
  const { id } = useParams<{ id: string }>();
  return <OrgDetail id={id} />;
}
