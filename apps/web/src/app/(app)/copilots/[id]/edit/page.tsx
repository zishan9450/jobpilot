import { notFound, redirect } from "next/navigation";
import { CopilotWizard } from "@/components/copilot-wizard";
import { draftOrEmpty, resumesForWizard } from "@/lib/copilot-screen";
import { requireUser } from "@/lib/supabase/server";

export const dynamic = "force-dynamic";

export default async function EditCopilotPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const { supabase, user } = await requireUser();
  const { data: profile } = await supabase.from("profiles").select("onboarding_step").single();
  if (!profile || profile.onboarding_step !== "done") redirect("/onboarding");
  const { data: row } = await supabase.from("copilots").select("*").eq("id", id).maybeSingle();
  if (!row) notFound();
  const [{ data: resumes }, { data: facts }] = await Promise.all([
    supabase.from("resumes").select("storage_path, filename, mime_type, extracted_text, is_primary").order("is_primary", { ascending: false }),
    supabase.from("profile_facts").select("skills, experience, source_text").eq("locked", true).limit(1).maybeSingle(),
  ]);
  return <CopilotWizard userId={user.id} initial={draftOrEmpty(row)} resumes={resumesForWizard(resumes ?? [], facts)} />;
}
