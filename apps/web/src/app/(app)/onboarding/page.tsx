import { OnboardingWizard } from "@/components/onboarding-wizard";
import { withUser } from "@/lib/supabase/server";

export const dynamic = "force-dynamic";

export default async function OnboardingPage() {
  const { user, result } = await withUser((supabase) =>
    Promise.all([
      supabase.from("profiles").select("full_name, phone, location, headline, onboarding_step").single(),
      supabase
        .from("profile_facts")
        .select("id, skills, experience, projects, education, extraction_status, source_text")
        .order("created_at", { ascending: false })
        .limit(1)
        .maybeSingle(),
    ]),
  );
  const [{ data: profile }, { data: facts }] = result;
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
