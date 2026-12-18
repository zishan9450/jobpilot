import Link from "next/link";
import { redirect } from "next/navigation";
import { CopilotList, type CopilotCard } from "@/components/copilot-list";
import { draftFromRow } from "@/lib/copilots";
import { withUser } from "@/lib/supabase/server";

export const dynamic = "force-dynamic";

export default async function CopilotsPage() {
  const { user, result } = await withUser((client) =>
    Promise.all([
      client.from("profiles").select("onboarding_step").single(),
      client.from("copilots").select("*").order("created_at", { ascending: false }),
      client.from("user_job_matches").select("copilot_id, label").not("copilot_id", "is", null),
      client.from("applications").select("copilot_id, status").not("copilot_id", "is", null),
    ]),
  );
  const [{ data: profile }, { data: rows }, { data: matches }, { data: applications }] = result;
  if (!profile || profile.onboarding_step !== "done") redirect("/onboarding");
  const cards: CopilotCard[] = (rows ?? []).map((row) => {
    const draft = draftFromRow(row);
    const id = String(row.id);
    return {
      ...draft,
      id,
      matches: (matches ?? []).filter((item) => item.copilot_id === id && !["reject", "filtered"].includes(item.label)).length,
      applied: (applications ?? []).filter((item) => item.copilot_id === id && ["submitted", "submit_unconfirmed"].includes(item.status)).length,
    };
  });

  return (
    <div className="mx-auto max-w-3xl">
      <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-3xl font-bold tracking-tight">Copilots</h1>
          <p className="mt-1 text-sm text-[#6B7280]">One agent per role. Pause one without stopping the others.</p>
        </div>
        <Link href="/copilots/new" className="rounded-full bg-[#E53935] px-5 py-2.5 text-sm font-semibold text-white hover:bg-[#C62828]">
          + Create New Copilot
        </Link>
      </div>
      <CopilotList userId={user.id} copilots={cards} />
    </div>
  );
}
