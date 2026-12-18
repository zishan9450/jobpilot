import type { ReactNode } from "react";
import { AppShell } from "@/components/app-shell";
import { requireUser, supabaseConfigured } from "@/lib/supabase/server";

export const dynamic = "force-dynamic";

export default async function AuthenticatedLayout({ children }: { children: ReactNode }) {
  if (!supabaseConfigured()) {
    return (
      <div className="mx-auto max-w-lg px-6 py-20">
        <h1 className="font-bold tracking-tight text-3xl">Supabase is not configured</h1>
        <p className="mt-3 text-sm text-muted-foreground">
          Copy apps/web/.env.example to apps/web/.env.local and set the URL and anon key from `npx supabase status`.
        </p>
      </div>
    );
  }
  const { user } = await requireUser();
  return <AppShell email={user.email ?? ""}>{children}</AppShell>;
}
