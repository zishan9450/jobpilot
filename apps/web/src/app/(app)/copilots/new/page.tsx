import { redirect } from "next/navigation";
import { CopilotWizard } from "@/components/copilot-wizard";
import { draftOrEmpty, mergeScreening, resumesForWizard, screeningSeed } from "@/lib/copilot-screen";
import { requireUser } from "@/lib/supabase/server";

export const dynamic = "force-dynamic";

export default async function NewCopilotPage() {
  const { supabase, user } = await requireUser();
  const { data: profile } = await supabase
    .from("profiles")
    .select("onboarding_step, phone, location, links")
    .single();
  if (!profile || profile.onboarding_step !== "done") redirect("/onboarding");
  const [{ data: resumes }, { data: facts }, { data: standing }] = await Promise.all([
    supabase.from("resumes").select("storage_path, filename, mime_type, extracted_text, is_primary").order("is_primary", { ascending: false }),
    supabase.from("profile_facts").select("skills, experience, source_text").eq("locked", true).order("locked_at", { ascending: false }).limit(1).maybeSingle(),
    supabase.from("standing_answers").select("notice_period, current_title, links").maybeSingle(),
  ]);
  const primary = (resumes ?? []).find((item) => item.is_primary) ?? resumes?.[0];
  const seed = screeningSeed({
    phone: profile.phone,
    location: profile.location,
    links: (profile.links as Record<string, string> | null) ?? {},
    notice: standing?.notice_period,
    title: standing?.current_title,
    standingLinks: (standing?.links as Record<string, string> | null) ?? {},
  });
  const draft = mergeScreening(draftOrEmpty(null), seed);
  if (primary) {
    draft.resume_path = primary.storage_path;
    draft.resume_filename = primary.filename;
  }
  return <CopilotWizard userId={user.id} initial={draft} resumes={resumesForWizard(resumes ?? [], facts)} />;
}
