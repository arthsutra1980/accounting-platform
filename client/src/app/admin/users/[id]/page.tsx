"use client";

import { useParams } from "next/navigation";

import { UserDetail } from "@/components/admin/users";

export default function AdminUserPage() {
  const { id } = useParams<{ id: string }>();
  return <UserDetail id={id} />;
}
