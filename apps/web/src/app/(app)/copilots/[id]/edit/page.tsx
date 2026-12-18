import { notFound, redirect } from "next/navigation";
import { CopilotWizard } from "@/components/copilot-wizard";
import { draftOrEmpty, resumesForWizard } from "@/lib/copilot-screen";
import { withUser } from "@/lib/supabase/server";

export const dynamic = "force-dynamic";

export default async function EditCopilotPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const { user, result } = await withUser((supabase) =>
    Promise.all([
      supabase.from("profiles").select("onboarding_step").single(),
      supabase.from("copilots").select("*").eq("id", id).maybeSingle(),
      supabase.from("resumes").select("storage_path, filename, mime_type, extracted_text, is_primary").order("is_primary", { ascending: false }),
      supabase.from("profile_facts").select("skills, experience, source_text").eq("locked", true).limit(1).maybeSingle(),
    ]),
  );
  const [{ data: profile }, { data: row }, { data: resumes }, { data: facts }] = result;
  if (!profile || profile.onboarding_step !== "done") redirect("/onboarding");
  if (!row) notFound();
  return <CopilotWizard userId={user.id} initial={draftOrEmpty(row)} resumes={resumesForWizard(resumes ?? [], facts)} />;
}
