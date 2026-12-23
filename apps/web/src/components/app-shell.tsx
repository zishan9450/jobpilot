"use client";

import { Bot, CircleHelp, Files, Settings, UserRound, Zap } from "lucide-react";
import Link, { useLinkStatus } from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";

const LINKS = [
  { href: "/copilots", label: "Copilots", icon: Bot },
  { href: "/applications", label: "Applications", icon: Files },
  { href: "/quick-finish", label: "Quick-Finish", icon: Zap },
  { href: "/questions", label: "Questions", icon: CircleHelp },
  { href: "/profile", label: "Profile", icon: UserRound },
] as const;

function PendingLink({
  href,
  label,
  className,
  children,
}: {
  href: string;
  label: string;
  className: string;
  children: ReactNode;
}) {
  const pathname = usePathname();
  const active = pathname === href || pathname.startsWith(`${href}/`);
  return (
    <Link href={href} aria-label={label} aria-current={active ? "page" : undefined} className={className}>
      <PendingBody active={active}>{children}</PendingBody>
    </Link>
  );
}

function PendingBody({ active, children }: { active: boolean; children: ReactNode }) {
  const { pending } = useLinkStatus();
  return (
    <span
      aria-busy={pending}
      className={`inline-flex items-center gap-2 ${pending && !active ? "text-[#2338A0]" : ""} ${pending ? "opacity-80" : ""}`}
    >
      {children}
      {pending ? <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-[#E53935]" aria-hidden /> : null}
    </span>
  );
}

export function AppShell({ children, captchaCount = 0 }: { children: ReactNode; captchaCount?: number }) {
  const pathname = usePathname();
  return (
    <div className="min-h-screen bg-[#F3F5FC] text-[#111827]">
      <header className="sticky top-0 z-20 border-b border-[#E5E7EB] bg-white/95 backdrop-blur">
        <div className="mx-auto flex h-16 max-w-6xl items-center px-4">
          <PendingLink href="/copilots" label="JobPilot home" className="text-sm font-extrabold tracking-[0.16em]">
            JOBPILOT
          </PendingLink>
          <nav className="mx-auto hidden items-center gap-1 md:flex">
            {LINKS.map(({ href, label, icon: Icon }) => {
              const active = pathname === href || pathname.startsWith(`${href}/`);
              return (
                <PendingLink
                  key={href}
                  href={href}
                  label={label}
                  className={`inline-flex items-center gap-2 rounded-full px-3 py-2 text-sm font-medium ${
                    active ? "bg-[#EEF1FB] text-[#2338A0]" : "text-[#4B5563] hover:text-[#111827]"
                  }`}
                >
                  <Icon className="h-4 w-4" />
                  {label}
                  {href === "/quick-finish" && captchaCount > 0 ? (
                    <span className="rounded-full bg-[#E53935] px-1.5 text-[10px] font-semibold text-white">{captchaCount}</span>
                  ) : null}
                </PendingLink>
              );
            })}
          </nav>
          <PendingLink
            href="/profile"
            label="Settings"
            className="ml-auto rounded-full p-2 text-[#4B5563] hover:bg-[#F3F5FC] md:ml-0"
          >
            <Settings className="h-5 w-5" />
          </PendingLink>
        </div>
        <nav className="flex gap-1 overflow-x-auto border-t border-[#E5E7EB] px-3 py-2 md:hidden">
          {LINKS.map(({ href, label }) => (
            <PendingLink key={href} href={href} label={label} className="rounded-full px-3 py-1 text-sm text-[#4B5563]">
              {label}
              {href === "/quick-finish" && captchaCount > 0 ? ` (${captchaCount})` : ""}
            </PendingLink>
          ))}
        </nav>
      </header>
      <main className="mx-auto w-full max-w-6xl px-4 py-8">{children}</main>
    </div>
  );
}
