"use client";

import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { Suspense } from "react";

import {
  SettingsView,
  toSettingsTab,
} from "@/components/settings/settings-view";

function SettingsRoute() {
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  return (
    <SettingsView
      tab={toSettingsTab(params.get("tab"))}
      onTab={(tab) => router.replace(`${pathname}?tab=${tab}`, { scroll: false })}
    />
  );
}

export default function SettingsPage() {
  return (
    <Suspense>
      <SettingsRoute />
    </Suspense>
  );
}
