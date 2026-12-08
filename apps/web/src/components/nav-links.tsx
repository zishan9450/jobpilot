"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { cn } from "@/lib/utils";

const LINKS = [
  ["Dashboard", "/dashboard"],
  ["Matches", "/matches"],
  ["Tracker", "/tracker"],
  ["Answers", "/answers"],
  ["Questions", "/questions"],
  ["Settings", "/settings"],
] as const;

export function NavLinks() {
  const pathname = usePathname();
  return (
    <nav className="flex flex-wrap gap-1 text-sm">
      {LINKS.map(([label, href]) => {
        const active = pathname === href || pathname.startsWith(`${href}/`);
        return (
          <Link
            key={href}
            href={href}
            className={cn(
              "rounded-md px-3 py-2",
              active ? "bg-card text-foreground" : "text-muted-foreground hover:bg-card hover:text-foreground",
            )}
          >
            {label}
          </Link>
        );
      })}
    </nav>
  );
}
