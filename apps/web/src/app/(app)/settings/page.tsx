import { SettingsForm } from "@/components/settings-form";
import { requireUser } from "@/lib/supabase/server";

export const dynamic = "force-dynamic";

export default async function SettingsPage() {
  const { supabase, user } = await requireUser();
  const { data: profile } = await supabase.from("profiles").select("notify_email").single();
  const { data: preferences } = await supabase
    .from("preferences")
    .select(
      "titles, locations, remote, salary_floor, salary_currency, seniority, dealbreakers, exclude_companies, daily_application_cap, auto_apply, auto_submit, auto_submit_min_score, auto_submit_strong_only, auto_submit_min_label, auto_submit_allow_llm_answers, timezone, company_cooldown_days, ats_allowlist, pause_all, min_score, prepare_min_score",
    )
    .single();
  let hint: string | null = null;
  const worker = process.env.WORKER_URL;
  if (worker) {
    const { data: session } = await supabase.auth.getSession();
    const token = session.session?.access_token;
    if (token) {
      try {
        const response = await fetch(`${worker}/v1/secrets`, { headers: { Authorization: `Bearer ${token}` }, cache: "no-store" });
        if (response.ok) {
          const body = (await response.json()) as { hint?: string | null };
          hint = body.hint ?? null;
        }
      } catch {
        hint = null;
      }
    }
  }
  return (
    <div className="mx-auto max-w-2xl">
      <h1 className="font-serif text-4xl">Settings</h1>
      <div className="mt-6">
        <SettingsForm
          userId={user.id}
          notifyEmail={profile?.notify_email ?? true}
          hint={hint}
          preferences={{
            titles: preferences?.titles ?? [],
            locations: preferences?.locations ?? [],
            remote: preferences?.remote ?? "any",
            salary_floor: preferences?.salary_floor ?? null,
            salary_currency: preferences?.salary_currency ?? "INR",
            seniority: preferences?.seniority ?? [],
            dealbreakers: preferences?.dealbreakers ?? [],
            exclude_companies: preferences?.exclude_companies ?? [],
            daily_application_cap: preferences?.daily_application_cap ?? 5,
            auto_apply: preferences?.auto_apply ?? false,
            auto_submit: preferences?.auto_submit ?? false,
            auto_submit_min_score: Number(preferences?.auto_submit_min_score ?? 0.65),
            auto_submit_strong_only: preferences?.auto_submit_strong_only ?? false,
            auto_submit_min_label:
              preferences?.auto_submit_min_label === "strong" || preferences?.auto_submit_strong_only
                ? "strong"
                : "partial",
            auto_submit_allow_llm_answers: preferences?.auto_submit_allow_llm_answers ?? true,
            timezone: preferences?.timezone ?? "Asia/Kolkata",
            company_cooldown_days: preferences?.company_cooldown_days ?? 30,
            ats_allowlist: (preferences?.ats_allowlist ?? ["greenhouse", "ashby", "lever"]) as Array<
              "greenhouse" | "ashby" | "lever"
            >,
            pause_all: preferences?.pause_all ?? false,
            min_score: Number(preferences?.min_score ?? 0.28),
            prepare_min_score: Number(preferences?.prepare_min_score ?? 0.5),
          }}
        />
      </div>
    </div>
  );
}
