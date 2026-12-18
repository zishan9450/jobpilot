"use client";

import { Bot, CircleHelp, Files, Settings, UserRound } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";

const LINKS = [
  { href: "/copilots", label: "Copilots", icon: Bot },
  { href: "/applications", label: "Applications", icon: Files },
  { href: "/questions", label: "Questions", icon: CircleHelp },
  { href: "/profile", label: "Profile", icon: UserRound },
] as const;

export function AppShell({ children }: { email?: string; children: ReactNode }) {
  const pathname = usePathname();
  return (
    <div className="min-h-screen bg-[#F3F5FC] text-[#111827]">
      <header className="sticky top-0 z-20 border-b border-[#E5E7EB] bg-white/95 backdrop-blur">
        <div className="mx-auto flex h-16 max-w-6xl items-center px-4">
          <Link href="/copilots" className="text-sm font-extrabold tracking-[0.16em]">
            JOBPILOT
          </Link>
          <nav className="mx-auto hidden items-center gap-1 md:flex">
            {LINKS.map(({ href, label, icon: Icon }) => {
              const active = pathname === href || pathname.startsWith(`${href}/`);
              return (
                <Link
                  key={href}
                  href={href}
                  className={`inline-flex items-center gap-2 rounded-full px-3 py-2 text-sm font-medium ${
                    active ? "bg-[#EEF1FB] text-[#2338A0]" : "text-[#4B5563] hover:text-[#111827]"
                  }`}
                >
                  <Icon className="h-4 w-4" />
                  {label}
                </Link>
              );
            })}
          </nav>
          <Link href="/profile" aria-label="Settings" className="ml-auto rounded-full p-2 text-[#4B5563] hover:bg-[#F3F5FC] md:ml-0">
            <Settings className="h-5 w-5" />
          </Link>
        </div>
        <nav className="flex gap-1 overflow-x-auto border-t border-[#E5E7EB] px-3 py-2 md:hidden">
          {LINKS.map(({ href, label }) => (
            <Link key={href} href={href} className="rounded-full px-3 py-1 text-sm text-[#4B5563]">
              {label}
            </Link>
          ))}
        </nav>
      </header>
      <main className="mx-auto w-full max-w-6xl px-4 py-8">{children}</main>
    </div>
  );
}
