import { redirect } from "next/navigation";
import { TrackerBoard, type TrackerCard } from "@/components/tracker-board";
import { requireUser } from "@/lib/supabase/server";

export const dynamic = "force-dynamic";

export default async function TrackerPage() {
  const { supabase, user } = await requireUser();
  const { data: profile } = await supabase.from("profiles").select("onboarding_step").single();
  if (profile?.onboarding_step !== "done") redirect("/onboarding");
  const { data } = await supabase
    .from("applications")
    .select("id, company, title, url, status, notes, source, review")
    .order("updated_at", { ascending: false });
  return (
    <div>
      <h1 className="font-bold tracking-tight text-4xl">Tracker</h1>
      <p className="mt-2 text-sm text-muted-foreground">Move a card when you hear back. The worker is the only one that can mark a pipeline application submitted.</p>
      <div className="mt-6">
        <TrackerBoard userId={user.id} cards={(data ?? []) as TrackerCard[]} />
      </div>
    </div>
  );
}
