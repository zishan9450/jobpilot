import Link from "next/link";
import { SettingsForm } from "@/components/settings-form";
import { requireUser } from "@/lib/supabase/server";

export const dynamic = "force-dynamic";

export default async function ProfilePage() {
  const { supabase, user } = await requireUser();
  const { data: profile } = await supabase.from("profiles").select("notify_email, full_name, email, phone, location, headline").single();
  const { data: preferences } = await supabase
    .from("preferences")
    .select(
      "titles, locations, remote, salary_floor, salary_currency, seniority, dealbreakers, exclude_companies, daily_application_cap, auto_apply, auto_submit, auto_submit_min_score, auto_submit_strong_only, auto_submit_min_label, auto_submit_allow_llm_answers, timezone, company_cooldown_days, ats_allowlist, pause_all, min_score, prepare_min_score",
    )
    .single();
  const { data: resumes } = await supabase
    .from("resumes")
    .select("id, filename, is_primary, created_at")
    .order("created_at", { ascending: false });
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
    <div className="mx-auto max-w-2xl space-y-6">
      <div>
        <h1 className="text-3xl font-bold tracking-tight">Profile</h1>
        <p className="mt-1 text-sm text-[#6B7280]">{profile?.email || user.email}</p>
      </div>
      <section className="rounded-2xl border border-[#E5E7EB] bg-white p-5 shadow-sm">
        <h2 className="text-lg font-semibold">{profile?.full_name || "Your profile"}</h2>
        <p className="mt-1 text-sm text-[#6B7280]">{profile?.headline}</p>
        <p className="mt-2 text-sm">{[profile?.phone, profile?.location].filter(Boolean).join(" · ")}</p>
        <div className="mt-4 flex gap-3 text-sm font-medium">
          <Link href="/settings/answers" className="text-[#2338A0]">
            Standing answers
          </Link>
          <Link href="/onboarding" className="text-[#6B7280]">
            Edit resume facts
          </Link>
        </div>
      </section>
      <section className="rounded-2xl border border-[#E5E7EB] bg-white p-5 shadow-sm">
        <h2 className="text-lg font-semibold">Resumes</h2>
        <ul className="mt-3 space-y-2 text-sm">
          {(resumes ?? []).map((resume) => (
            <li key={resume.id} className="flex items-center justify-between rounded-xl bg-[#F8F9FD] px-3 py-2">
              <span>{resume.filename}</span>
              {resume.is_primary ? <span className="rounded-full bg-[#DCFCE7] px-2 py-0.5 text-xs text-[#15803D]">Primary</span> : null}
            </li>
          ))}
          {(resumes ?? []).length === 0 ? <li className="text-[#6B7280]">No resume uploaded yet.</li> : null}
        </ul>
      </section>
      <section className="rounded-2xl border border-[#E5E7EB] bg-white p-5 shadow-sm">
        <h2 className="mb-4 text-lg font-semibold">Settings</h2>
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
              preferences?.auto_submit_min_label === "strong" || preferences?.auto_submit_strong_only ? "strong" : "partial",
            auto_submit_allow_llm_answers: preferences?.auto_submit_allow_llm_answers ?? true,
            timezone: preferences?.timezone ?? "Asia/Kolkata",
            company_cooldown_days: preferences?.company_cooldown_days ?? 30,
            ats_allowlist: (preferences?.ats_allowlist ?? ["greenhouse", "ashby", "lever"]) as Array<"greenhouse" | "ashby" | "lever">,
            pause_all: preferences?.pause_all ?? false,
            min_score: Number(preferences?.min_score ?? 0.28),
            prepare_min_score: Number(preferences?.prepare_min_score ?? 0.5),
          }}
        />
      </section>
    </div>
  );
}
