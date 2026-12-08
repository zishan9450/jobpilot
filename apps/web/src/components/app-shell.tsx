import type { ReactNode } from "react";
import Link from "next/link";
import { NavLinks } from "@/components/nav-links";

export function AppShell({ email, children }: { email: string; children: ReactNode }) {
  return (
    <div className="mx-auto flex min-h-screen max-w-6xl flex-col px-4">
      <header className="flex flex-wrap items-center justify-between gap-4 py-5">
        <Link href="/dashboard" className="font-serif text-2xl tracking-tight">
          Jobpilot
        </Link>
        <NavLinks />
        <p className="max-w-[14rem] truncate text-xs text-muted-foreground">{email}</p>
      </header>
      <main className="flex-1 pb-16">{children}</main>
    </div>
  );
}
