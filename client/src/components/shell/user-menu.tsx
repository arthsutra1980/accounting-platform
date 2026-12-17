"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { LogOut, ShieldCheck } from "lucide-react";

import { useAuth } from "@/lib/auth/auth-context";

const item =
  "flex w-full items-center gap-2 rounded-md px-2.5 py-1.5 text-left text-[13px] text-fg hover:bg-brand-subtle/60";

/** The account menu. Admin appears only for platform admins (plan 0023 AC7). */
export function UserMenu() {
  const { user, logout } = useAuth();
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const away = (e: MouseEvent) => {
      if (!ref.current?.contains(e.target as Node)) setOpen(false);
    };
    const esc = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("mousedown", away);
    document.addEventListener("keydown", esc);
    return () => {
      document.removeEventListener("mousedown", away);
      document.removeEventListener("keydown", esc);
    };
  }, [open]);

  if (!user) return null;
  const initials = user.name
    .split(" ")
    .map((p) => p[0])
    .slice(0, 2)
    .join("")
    .toUpperCase();

  return (
    <div ref={ref} className="relative shrink-0">
      <button
        type="button"
        aria-label="Account menu"
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
        className="grid size-[30px] place-items-center rounded-full bg-dr-soft text-[12px] font-bold text-dr"
      >
        {initials}
      </button>
      {open && (
        <div className="absolute right-0 top-full z-50 mt-1.5 w-56 rounded-lg border border-border bg-surface p-1.5 text-fg shadow-2xl">
          <div className="border-b border-line-soft px-2.5 pb-2 pt-1">
            <div className="truncate text-[13px] font-medium">{user.name}</div>
            <div className="truncate text-[11.5px] text-muted">{user.email}</div>
          </div>
          {user.is_platform_admin && (
            <Link href="/admin" onClick={() => setOpen(false)} className={`mt-1 ${item}`}>
              <ShieldCheck className="size-4 opacity-80" /> Admin
            </Link>
          )}
          <button type="button" onClick={() => void logout()} className={`mt-1 ${item}`}>
            <LogOut className="size-4 opacity-80" /> Log out
          </button>
        </div>
      )}
    </div>
  );
}
