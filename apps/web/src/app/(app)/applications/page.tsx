import Link from "next/link";
import { redirect } from "next/navigation";
import { ApplicationList, type ApplicationCard } from "@/components/application-list";
import { withUser } from "@/lib/supabase/server";

export const dynamic = "force-dynamic";

export default async function ApplicationsPage() {
  const { result } = await withUser((supabase) =>
    Promise.all([
      supabase.from("profiles").select("onboarding_step").single(),
      supabase
        .from("applications")
        .select("id, company, title, url, status, notes, review, copilot_id, copilots(name)")
        .order("updated_at", { ascending: false }),
    ]),
  );
  const [{ data: profile }, { data }] = result;
  if (!profile || profile.onboarding_step !== "done") redirect("/onboarding");
  const cards: ApplicationCard[] = (data ?? []).map((row) => {
    const review = (row.review ?? {}) as { hold_reason?: string };
    const joined = row.copilots as { name?: string } | { name?: string }[] | null;
    const copilot = Array.isArray(joined) ? joined[0]?.name ?? "" : joined?.name ?? "";
    return {
      id: row.id as string,
      company: row.company as string,
      title: row.title as string,
      url: row.url as string,
      status: row.status as string,
      notes: (row.notes as string) ?? "",
      hold: review.hold_reason || (row.notes as string) || "",
      copilot,
    };
  });
  return (
    <div className="mx-auto max-w-3xl">
      <div className="mb-6 flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-3xl font-bold tracking-tight">Applications</h1>
          <p className="mt-1 text-sm text-[#6B7280]">Prepared packets, holds, and what each copilot matched.</p>
        </div>
        <Link href="/tracker" className="text-sm font-medium text-[#2338A0]">
          Board view
        </Link>
      </div>
      <ApplicationList cards={cards} />
    </div>
  );
}
