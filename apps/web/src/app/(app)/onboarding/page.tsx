import { OnboardingWizard } from "@/components/onboarding-wizard";
import { requireUser } from "@/lib/supabase/server";

export const dynamic = "force-dynamic";

export default async function OnboardingPage() {
  const { supabase, user } = await requireUser();
  const { data: profile } = await supabase
    .from("profiles")
    .select("full_name, phone, location, headline, onboarding_step")
    .eq("user_id", user.id)
    .single();
  const { data: facts } = await supabase
    .from("profile_facts")
    .select("id, skills, experience, projects, education, extraction_status, source_text")
    .eq("user_id", user.id)
    .order("created_at", { ascending: false })
    .limit(1)
    .maybeSingle();
  return (
    <OnboardingWizard
      userId={user.id}
      email={user.email ?? ""}
      step={profile?.onboarding_step ?? "resume"}
      profile={{
        full_name: profile?.full_name ?? "",
        phone: profile?.phone ?? "",
        location: profile?.location ?? "",
        headline: profile?.headline ?? "",
      }}
      facts={facts}
    />
  );
}
