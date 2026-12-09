import type { ReactNode } from "react";
import Link from "next/link";

const LINKS = [
  ["Dashboard", "/dashboard"],
  ["Matches", "/matches"],
  ["Tracker", "/tracker"],
  ["Answers", "/answers"],
  ["Questions", "/questions"],
  ["Settings", "/settings"],
  ["My answers", "/settings/answers"],
] as const;

export function AppShell({ email, children }: { email: string; children: ReactNode }) {
  return (
    <div className="mx-auto flex min-h-screen max-w-6xl flex-col px-4">
      <header className="flex flex-wrap items-center justify-between gap-4 py-5">
        <Link href="/dashboard" className="font-serif text-2xl tracking-tight">
          Jobpilot
        </Link>
        <nav className="flex flex-wrap gap-1 text-sm">
          {LINKS.map(([label, href]) => (
            <Link key={href} href={href} className="rounded-md px-3 py-2 text-muted-foreground hover:bg-card hover:text-foreground">
              {label}
            </Link>
          ))}
        </nav>
        <p className="text-xs text-muted-foreground">{email}</p>
      </header>
      <main className="flex-1 pb-16">{children}</main>
    </div>
  );
}
