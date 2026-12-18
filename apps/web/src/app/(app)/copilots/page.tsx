import Link from "next/link";
import { redirect } from "next/navigation";
import { CopilotList, type CopilotCard } from "@/components/copilot-list";
import { draftFromRow } from "@/lib/copilots";
import { requireUser } from "@/lib/supabase/server";

export const dynamic = "force-dynamic";

export default async function CopilotsPage() {
  const { supabase, user } = await requireUser();
  const { data: profile } = await supabase.from("profiles").select("onboarding_step").single();
  if (!profile || profile.onboarding_step !== "done") redirect("/onboarding");
  await supabase.rpc("ensure_default_copilot");
  const { data: rows } = await supabase.from("copilots").select("*").order("created_at", { ascending: false });
  const ids = (rows ?? []).map((row) => row.id as string);
  const [{ data: matches }, { data: applications }] = await Promise.all([
    ids.length
      ? supabase.from("user_job_matches").select("copilot_id, label").in("copilot_id", ids)
      : Promise.resolve({ data: [] as { copilot_id: string; label: string }[] }),
    ids.length
      ? supabase.from("applications").select("copilot_id, status").in("copilot_id", ids)
      : Promise.resolve({ data: [] as { copilot_id: string; status: string }[] }),
  ]);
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
