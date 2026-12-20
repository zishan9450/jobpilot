"use client";

import { ChevronDown, ChevronUp, Lightbulb, Pencil } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";
import { FieldLabel, Pill, TagInput, Toggle } from "@/components/copilot-controls";
import { autoSubmitFromCopilots } from "@/lib/apply-mode";
import { enqueueWork } from "@/lib/enqueue";
import {
  JOB_TYPES,
  MATCH_STOPS,
  NOTICE_PERIODS,
  SENIORITY,
  TIME_ZONES,
  composedLocation,
  copilotName,
  fillEmptyScreening,
  similarTitles,
  splitKeywords,
  standingPayload,
  toRow,
  type CopilotDraft,
  type Screening,
  type StandingView,
} from "@/lib/copilots";
import { createClient } from "@/lib/supabase/client";
import { minuteKey } from "@/lib/utils";

export type ResumeOption = {
  storage_path: string;
  filename: string;
  mime_type: string;
  chars: number;
  skills: number;
  roles: number;
};

const STEPS = ["Work & titles", "Filters", "Screening", "Apply mode"] as const;

export function CopilotWizard({
  userId,
  initial,
  resumes,
}: {
  userId: string;
  initial: CopilotDraft;
  resumes: ResumeOption[];
}) {
  const router = useRouter();
  const [step, setStep] = useState(0);
  const [draft, setDraft] = useState(initial);
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);
  const [advanced, setAdvanced] = useState(false);
  const [writingOpen, setWritingOpen] = useState(Boolean(initial.writing_style));
  const [extraOpen, setExtraOpen] = useState(false);
  const [includeText, setIncludeText] = useState(initial.include_keywords.join(", "));
  const [excludeText, setExcludeText] = useState(initial.exclude_keywords.join(", "));
  const standingLoaded = useRef(Boolean(initial.id));
  const suggestions = useMemo(() => similarTitles(draft.job_titles), [draft.job_titles]);

  useEffect(() => {
    if (initial.id) return;
    let cancelled = false;
    fetch("/api/settings/standing")
      .then((response) => (response.ok ? response.json() : null))
      .then((view: StandingView | null) => {
        if (!view || cancelled) return;
        standingLoaded.current = true;
        setDraft((current) => ({ ...current, screening: fillEmptyScreening(current.screening, view) }));
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [initial.id]);

  function patch(partial: Partial<CopilotDraft>) {
    setDraft((current) => ({ ...current, ...partial }));
  }
  function screen(partial: Partial<Screening>) {
    setDraft((current) => ({ ...current, screening: { ...current.screening, ...partial } }));
  }
  function toggleValue(list: string[], value: string) {
    return list.includes(value) ? list.filter((item) => item !== value) : [...list, value];
  }

  async function persist(nextStatus: CopilotDraft["status"]) {
    const supabase = createClient();
    const current = {
      ...draft,
      include_keywords: splitKeywords(includeText),
      exclude_keywords: splitKeywords(excludeText),
      status: nextStatus,
      name: copilotName(draft),
    };
    const payload = toRow(current, userId);
    let id = current.id;
    if (id) {
      const { error: updateError } = await supabase.from("copilots").update(payload).eq("id", id);
      if (updateError) throw new Error(updateError.message);
    } else {
      const { data, error: insertError } = await supabase.from("copilots").insert(payload).select("id").single();
      if (insertError || !data) throw new Error(insertError?.message ?? "Could not save the copilot");
      id = data.id as string;
    }
    const location = composedLocation(current.screening);
    const { data: profile } = await supabase.from("profiles").select("links").eq("user_id", userId).maybeSingle();
    const links = { ...((profile?.links as Record<string, string> | null) ?? {}) };
    if (current.screening.no_linkedin) delete links.linkedin;
    else if (current.screening.linkedin_url) links.linkedin = current.screening.linkedin_url;
    await supabase
      .from("profiles")
      .update({
        phone: current.screening.phone,
        ...(location ? { location } : {}),
        links,
      })
      .eq("user_id", userId);
    const { data: standingRow } = await supabase.from("standing_answers").select("links").eq("user_id", userId).maybeSingle();
    const standingLinks = { ...((standingRow?.links as Record<string, string> | null) ?? {}) };
    if (current.screening.no_linkedin) delete standingLinks.linkedin;
    else if (current.screening.linkedin_url) standingLinks.linkedin = current.screening.linkedin_url;
    await supabase.from("standing_answers").upsert(
      {
        user_id: userId,
        notice_period: current.screening.notice_period,
        current_title: current.screening.current_title,
        links: standingLinks,
      },
      { onConflict: "user_id" },
    );
    const existingStanding = await fetch("/api/settings/standing")
      .then((response) => (response.ok ? (response.json() as Promise<StandingView>) : ({} as StandingView)))
      .catch(() => ({}) as StandingView);
    if (existingStanding && Object.keys(existingStanding).length) standingLoaded.current = true;
    await fetch("/api/settings/standing", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(standingPayload(current.screening, existingStanding, standingLoaded.current)),
    }).catch(() => undefined);
    const { data: modeRows } = await supabase.from("copilots").select("status, apply_mode").eq("user_id", userId);
    await supabase
      .from("preferences")
      .update({ auto_submit: autoSubmitFromCopilots(modeRows ?? []) })
      .eq("user_id", userId);
    return id;
  }

  async function save(close: boolean) {
    if (!draft.job_titles.length) {
      setStep(0);
      setError("Add at least one job title.");
      return;
    }
    if (!draft.remote_enabled && !draft.onsite_enabled) {
      setStep(0);
      setError("Turn on remote, on-site, or both.");
      return;
    }
    setPending(true);
    setError(null);
    try {
      const id = await persist(draft.status === "active" ? "active" : "draft");
      if (!id) throw new Error("Could not save the copilot");
      if (close) router.push("/copilots");
      else router.push(`/copilots/${id}/preview`);
      router.refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save");
    } finally {
      setPending(false);
    }
  }

  async function upload(file: File, kind: "resume" | "cover") {
    setPending(true);
    setError(null);
    try {
      const supabase = createClient();
      const path = `${userId}/${crypto.randomUUID()}-${file.name.replace(/[^\w.]+/g, "_")}`;
      const uploaded = await supabase.storage.from("resumes").upload(path, file, { contentType: file.type || "application/pdf" });
      if (uploaded.error) throw new Error(uploaded.error.message);
      if (kind === "resume") {
        await supabase.from("resumes").insert({
          user_id: userId,
          storage_path: path,
          filename: file.name,
          mime_type: file.type || "application/pdf",
          is_primary: false,
        });
        await enqueueWork("extract_resume", {}, minuteKey("extract", path)).catch(() => undefined);
        patch({ resume_path: path, resume_filename: file.name });
      } else {
        patch({ cover_letter_path: path, cover_letter_mode: "generic" });
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Upload failed");
    } finally {
      setPending(false);
    }
  }

  const selectedResume = resumes.find((item) => item.storage_path === draft.resume_path) ?? resumes[0];
  const quality = selectedResume
    ? {
        length: selectedResume.chars >= 700 || selectedResume.roles >= 2 ? "Good" : "Fair",
        content: selectedResume.skills >= 5 ? "Good" : selectedResume.skills ? "Fair" : "Thin",
        ats: /pdf/i.test(selectedResume.mime_type) ? "Good" : "Check",
      }
    : null;

  return (
    <div className="mx-auto max-w-3xl px-4 sm:px-0">
      <div className="mb-6 text-center">
        <h1 className="text-3xl font-bold tracking-tight text-[#111827]">Copilot Configuration</h1>
        <p className="mt-2 text-sm text-[#6B7280]">Step {step + 1} of 4</p>
        <p className="mt-1 text-base font-medium text-[#111827]">
          {step === 0 && "First, select the Work Location and Jobs you are looking for"}
          {step === 1 && "Next, narrow your search with optional filters"}
          {step === 2 && "Doing great so far! Now let's complete screening questions"}
          {step === 3 && "Final Step!"}
        </p>
      </div>
      <div className="rounded-2xl border border-[#E5E7EB] bg-white p-6 shadow-sm sm:p-8">
        <ol className="mb-8 flex gap-2 text-xs font-medium text-[#6B7280]">
          {STEPS.map((label, index) => (
            <li key={label} className={`flex-1 border-t-2 pt-2 ${index <= step ? "border-[#2338A0] text-[#2338A0]" : "border-[#E5E7EB]"}`}>
              {label}
            </li>
          ))}
        </ol>

        {step === 0 ? (
          <div className="space-y-8">
            <section>
              <FieldLabel hint="Are you looking for jobs that are remote, have a physical location, or both?">Work Location</FieldLabel>
              <div className="space-y-4">
                <Toggle checked={draft.remote_enabled} label="Remote Jobs" onChange={(remote_enabled) => patch({ remote_enabled })} />
                {draft.remote_enabled ? (
                  <TagInput values={draft.remote_regions} placeholder="Worldwide" onChange={(remote_regions) => patch({ remote_regions })} />
                ) : null}
                <Toggle
                  checked={draft.onsite_enabled}
                  label="On-site Jobs / Hybrid"
                  onChange={(onsite_enabled) => patch({ onsite_enabled })}
                />
                {draft.onsite_enabled ? (
                  <TagInput
                    values={draft.onsite_locations}
                    placeholder="Anywhere in India"
                    onChange={(onsite_locations) => patch({ onsite_locations })}
                  />
                ) : null}
              </div>
            </section>
            <section>
              <FieldLabel hint="What job types are you looking for? Select at least one.">Job Types</FieldLabel>
              <div className="flex flex-wrap gap-2">
                {JOB_TYPES.map((item) => (
                  <Pill
                    key={item.id}
                    selected={draft.job_types.includes(item.id)}
                    onClick={() => patch({ job_types: toggleValue(draft.job_types, item.id) })}
                  >
                    {item.label}
                  </Pill>
                ))}
              </div>
            </section>
            <section>
              <FieldLabel>Search Method</FieldLabel>
              <div className="flex max-w-full flex-wrap gap-1 rounded-full bg-[#F3F4F6] p-1">
                {(
                  [
                    ["keywords", "Job Title Keywords"],
                    ["favorites", "Favorite Jobs"],
                    ["applied", "Applied Jobs"],
                  ] as const
                ).map(([id, label]) => (
                  <button
                    key={id}
                    type="button"
                    onClick={() => patch({ search_method: id })}
                    className={`whitespace-nowrap rounded-full px-4 py-2 text-sm font-medium ${
                      draft.search_method === id ? "bg-[#2338A0] text-white" : "text-[#4B5563]"
                    }`}
                  >
                    {label}
                  </button>
                ))}
              </div>
            </section>
            <section>
              <FieldLabel hint="What job titles are you looking for? Type in and select up to 5">Job Titles</FieldLabel>
              <TagInput
                values={draft.job_titles}
                max={5}
                placeholder="Data Engineer"
                onChange={(job_titles) => patch({ job_titles })}
              />
              {suggestions.length ? (
                <button
                  type="button"
                  className="mt-3 text-sm font-medium text-[#E53935]"
                  onClick={() => patch({ job_titles: [...draft.job_titles, ...suggestions].slice(0, 5) })}
                >
                  <Lightbulb className="mr-1 inline h-4 w-4" />
                  Tip: Adding similar job titles helps to find more jobs — don’t miss out!{" "}
                  <span className="underline">Click to add similar job titles</span>
                </button>
              ) : null}
            </section>
          </div>
        ) : null}

        {step === 1 ? (
          <div className="space-y-8">
            <section className="rounded-2xl bg-[#F4F1FB] p-5">
              <div className="flex items-center gap-3">
                <Toggle checked={draft.job_match_enabled} label="Job Match" onChange={(job_match_enabled) => patch({ job_match_enabled })} />
              </div>
              <p className="mt-3 text-sm text-[#4B5563]">
                Your copilot will <strong>only</strong> apply to jobs where you meet <strong>more than half</strong> of the key requirements.
              </p>
              <div className="mt-6">
                <input
                  aria-label="Job match level"
                  type="range"
                  min={0}
                  max={2}
                  step={1}
                  value={MATCH_STOPS.findIndex((item) => item.id === draft.match_level)}
                  onChange={(event) => patch({ match_level: MATCH_STOPS[Number(event.target.value)].id })}
                  className="w-full accent-[#2338A0]"
                  disabled={!draft.job_match_enabled}
                />
                <div className="mt-2 flex justify-between text-sm text-[#374151]">
                  {MATCH_STOPS.map((item) => (
                    <span key={item.id} className={item.id === draft.match_level ? "font-semibold text-[#2338A0]" : ""}>
                      {item.label}
                    </span>
                  ))}
                </div>
              </div>
            </section>
            <section>
              <FieldLabel hint="Filter jobs by seniority.">Seniority (optional)</FieldLabel>
              <div className="flex flex-wrap gap-2">
                {SENIORITY.map((level) => (
                  <Pill
                    key={level}
                    selected={draft.seniority_levels.includes(level)}
                    onClick={() => patch({ seniority_levels: toggleValue(draft.seniority_levels, level) })}
                  >
                    {level}
                  </Pill>
                ))}
              </div>
            </section>
            <section>
              <FieldLabel hint="Filter remote jobs by time zone.">Time Zones (optional)</FieldLabel>
              <div className="rounded-2xl border border-[#E5E7EB] p-3">
                <div className="flex flex-wrap gap-2">
                  {TIME_ZONES.map((zone) => (
                    <button
                      key={zone}
                      type="button"
                      onClick={() => patch({ time_zones: toggleValue(draft.time_zones, zone) })}
                      className={`rounded-full px-3 py-1 text-sm ${
                        draft.time_zones.includes(zone) ? "bg-[#2338A0] text-white" : "bg-[#F3F4F6] text-[#374151]"
                      }`}
                    >
                      {zone}
                    </button>
                  ))}
                </div>
              </div>
              <label className="mt-3 flex items-center gap-2 text-sm text-[#111827]">
                <input
                  type="checkbox"
                  checked={draft.include_flexible_timezone}
                  onChange={(event) => patch({ include_flexible_timezone: event.target.checked })}
                  className="h-4 w-4 accent-[#2338A0]"
                />
                Include jobs that are open to any time zone / flexible
              </label>
            </section>
            <section className="border-t border-[#E5E7EB] pt-4">
              <button type="button" className="flex w-full items-center justify-between text-left" onClick={() => setAdvanced((open) => !open)}>
                <span className="text-xl font-bold">Advanced Filters</span>
                {advanced ? <ChevronUp /> : <ChevronDown />}
              </button>
              {advanced ? (
                <div className="mt-5 space-y-5">
                  <FieldLabel>Industry (optional)</FieldLabel>
                  <TagInput values={draft.industries} placeholder="Select your preferred industries / sectors" onChange={(industries) => patch({ industries })} />
                  <FieldLabel hint="Only apply to jobs in the following languages:">Job Description Language (optional)</FieldLabel>
                  <TagInput values={draft.languages} placeholder="English" onChange={(languages) => patch({ languages })} />
                  <div>
                    <p className="text-xs font-semibold tracking-wide text-[#2338A0]">INCLUDE</p>
                    <p className="mb-2 text-sm text-[#6B7280]">Only apply to jobs that include any of these keywords in the job description.</p>
                    <input
                      value={includeText}
                      onChange={(event) => setIncludeText(event.target.value)}
                      placeholder="Type in keywords separated by commas"
                      className="h-11 w-full rounded-full border border-[#E5E7EB] px-4 text-sm outline-none focus:ring-2 focus:ring-[#2338A0]"
                    />
                  </div>
                  <div>
                    <p className="text-xs font-semibold tracking-wide text-[#E53935]">EXCLUDE</p>
                    <p className="mb-2 text-sm text-[#6B7280]">Exclude jobs that contain any of these keywords in the job description.</p>
                    <input
                      value={excludeText}
                      onChange={(event) => setExcludeText(event.target.value)}
                      placeholder="Type in keywords separated by commas"
                      className="h-11 w-full rounded-full border border-[#E5E7EB] px-4 text-sm outline-none focus:ring-2 focus:ring-[#2338A0]"
                    />
                  </div>
                  <FieldLabel hint="Select companies to exclude so your copilot doesn’t apply for any jobs at these companies.">
                    Exclude Companies (optional)
                  </FieldLabel>
                  <TagInput
                    values={draft.exclude_companies}
                    placeholder="Type in and select companies to exclude"
                    onChange={(exclude_companies) => patch({ exclude_companies })}
                  />
                </div>
              ) : null}
            </section>
          </div>
        ) : null}

        {step === 2 ? (
          <div className="space-y-6">
            <section className="rounded-2xl border border-[#E5E7EB] p-4">
              <p className="text-sm font-medium">Selected Resume</p>
              <div className="mt-2 flex flex-wrap items-center justify-between gap-3">
                <p className="text-sm text-[#E53935]">{draft.resume_filename || selectedResume?.filename || "No resume uploaded yet"}</p>
                <label className="inline-flex cursor-pointer items-center gap-1 text-sm text-[#6B7280]">
                  <Pencil className="h-4 w-4" />
                  <input
                    type="file"
                    accept="application/pdf"
                    className="hidden"
                    onChange={(event) => {
                      const file = event.target.files?.[0];
                      if (file) void upload(file, "resume");
                    }}
                  />
                </label>
              </div>
              {resumes.length > 1 ? (
                <select
                  className="mt-3 h-10 w-full rounded-full border border-[#E5E7EB] px-3 text-sm"
                  value={draft.resume_path}
                  onChange={(event) => {
                    const resume = resumes.find((item) => item.storage_path === event.target.value);
                    patch({ resume_path: event.target.value, resume_filename: resume?.filename ?? "" });
                  }}
                >
                  <option value="">Use my primary resume</option>
                  {resumes.map((resume) => (
                    <option key={resume.storage_path} value={resume.storage_path}>
                      {resume.filename}
                    </option>
                  ))}
                </select>
              ) : null}
              {quality ? (
                <dl className="mt-3 space-y-1 text-sm">
                  {(
                    [
                      ["Length", quality.length],
                      ["Content", quality.content],
                      ["ATS-friendly", quality.ats],
                    ] as const
                  ).map(([label, value]) => (
                    <div key={label} className="flex items-center justify-between">
                      <dt className="text-[#6B7280]">{label}</dt>
                      <dd className={`rounded-full px-2 py-0.5 text-xs font-medium ${value === "Good" ? "bg-[#DCFCE7] text-[#15803D]" : "bg-slate-100 text-slate-600"}`}>
                        {value}
                      </dd>
                    </div>
                  ))}
                </dl>
              ) : null}
            </section>
            <section>
              <FieldLabel>Cover Letter</FieldLabel>
              <div className="flex flex-wrap gap-2">
                <Pill selected={draft.cover_letter_mode === "tailored"} onClick={() => patch({ cover_letter_mode: "tailored" })}>
                  Automatically generate a tailored cover letter for each job
                </Pill>
                <Pill selected={draft.cover_letter_mode === "generic"} onClick={() => patch({ cover_letter_mode: "generic" })}>
                  Upload my own generic Cover Letter
                </Pill>
              </div>
              {draft.cover_letter_mode === "generic" ? (
                <label className="mt-3 inline-flex cursor-pointer text-sm text-[#E53935]">
                  {draft.cover_letter_path ? "Replace cover letter" : "Choose a file"}
                  <input
                    type="file"
                    accept=".pdf,.txt,.md,text/plain,application/pdf"
                    className="hidden"
                    onChange={(event) => {
                      const file = event.target.files?.[0];
                      if (file) void upload(file, "cover");
                    }}
                  />
                </label>
              ) : null}
            </section>
            <label className="block text-sm">
              <span className="mb-1 block font-medium">Mobile number</span>
              <input
                value={draft.screening.phone}
                onChange={(event) => screen({ phone: event.target.value })}
                placeholder="+91 7752899706"
                className="h-11 w-full rounded-full border border-[#E5E7EB] px-4 outline-none focus:ring-2 focus:ring-[#2338A0]"
              />
            </label>
            <div className="grid gap-3 sm:grid-cols-2">
              {(
                [
                  ["country", "Country"],
                  ["city", "City"],
                  ["state", "State or Region"],
                  ["postcode", "Post code"],
                ] as const
              ).map(([key, label]) => (
                <label key={key} className="text-sm">
                  <span className="mb-1 block font-medium">{label}</span>
                  <input
                    value={draft.screening[key]}
                    onChange={(event) => screen({ [key]: event.target.value })}
                    className="h-11 w-full rounded-full border border-[#E5E7EB] px-4 outline-none focus:ring-2 focus:ring-[#2338A0]"
                  />
                </label>
              ))}
            </div>
            <label className="block text-sm">
              <span className="mb-1 block font-medium">Current or previous job title</span>
              <input
                value={draft.screening.current_title}
                onChange={(event) => screen({ current_title: event.target.value })}
                className="h-11 w-full rounded-full border border-[#E5E7EB] px-4 outline-none focus:ring-2 focus:ring-[#2338A0]"
              />
            </label>
            <div>
              <p className="mb-2 text-sm font-medium">Availability / notice period</p>
              <div className="flex flex-wrap gap-2">
                {NOTICE_PERIODS.map((period) => (
                  <Pill key={period} selected={draft.screening.notice_period === period} onClick={() => screen({ notice_period: period })}>
                    {period}
                  </Pill>
                ))}
              </div>
            </div>
            <div>
              <FieldLabel hint="Your copilot will only apply to jobs in countries where you have the legal right to work.">
                Authorized countries
              </FieldLabel>
              <TagInput
                values={draft.screening.authorized_countries}
                placeholder="India"
                onChange={(authorized_countries) => screen({ authorized_countries })}
              />
            </div>
            <div>
              <p className="mb-2 text-sm font-medium">Will you now or in the future require sponsorship for an employment visa?</p>
              <div className="flex gap-2">
                <Pill selected={draft.screening.requires_sponsorship} onClick={() => screen({ requires_sponsorship: true })}>
                  Yes
                </Pill>
                <Pill selected={!draft.screening.requires_sponsorship} onClick={() => screen({ requires_sponsorship: false })}>
                  No
                </Pill>
              </div>
            </div>
            <div>
              <FieldLabel hint="You can select up to 3">Nationality</FieldLabel>
              <TagInput
                values={draft.screening.nationalities}
                max={3}
                placeholder="Indian"
                onChange={(nationalities) => screen({ nationalities })}
              />
            </div>
            <div className="grid gap-3 sm:grid-cols-2">
              <label className="text-sm">
                <span className="mb-1 block font-medium">Current yearly salary</span>
                <input
                  value={draft.screening.current_salary}
                  onChange={(event) => screen({ current_salary: event.target.value })}
                  className="h-11 w-full rounded-full border border-[#E5E7EB] px-4 outline-none focus:ring-2 focus:ring-[#2338A0]"
                />
              </label>
              <label className="text-sm">
                <span className="mb-1 block font-medium">Expected yearly salary</span>
                <input
                  value={draft.screening.expected_salary}
                  onChange={(event) => screen({ expected_salary: event.target.value })}
                  className="h-11 w-full rounded-full border border-[#E5E7EB] px-4 outline-none focus:ring-2 focus:ring-[#2338A0]"
                />
              </label>
            </div>
            <label className="block text-sm">
              <span className="mb-1 block font-medium">Salary currency</span>
              <input
                value={draft.screening.salary_currency}
                onChange={(event) => screen({ salary_currency: event.target.value.toUpperCase() })}
                className="h-11 w-32 rounded-full border border-[#E5E7EB] px-4 outline-none focus:ring-2 focus:ring-[#2338A0]"
              />
            </label>
            <label className="block text-sm">
              <span className="mb-1 block font-medium">LinkedIn profile</span>
              <input
                value={draft.screening.linkedin_url}
                disabled={draft.screening.no_linkedin}
                onChange={(event) => screen({ linkedin_url: event.target.value })}
                placeholder="https://www.linkedin.com/in/..."
                className="h-11 w-full rounded-full border border-[#E5E7EB] px-4 outline-none focus:ring-2 focus:ring-[#2338A0] disabled:bg-slate-50"
              />
            </label>
            <label className="flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                checked={draft.screening.no_linkedin}
                onChange={(event) => screen({ no_linkedin: event.target.checked })}
                className="h-4 w-4 accent-[#2338A0]"
              />
              I don’t use LinkedIn
            </label>
            <label className="block text-sm">
              <span className="mb-1 flex justify-between font-medium">
                Experience summary
                <span className="font-normal text-[#6B7280]">{draft.screening.experience_summary.length}/500</span>
              </span>
              <textarea
                value={draft.screening.experience_summary}
                maxLength={500}
                onChange={(event) => screen({ experience_summary: event.target.value })}
                className="min-h-28 w-full rounded-2xl border border-[#E5E7EB] p-3 outline-none focus:ring-2 focus:ring-[#2338A0]"
              />
            </label>
            <section>
              <button type="button" className="flex w-full items-center justify-between text-left" onClick={() => setExtraOpen((open) => !open)}>
                <span className="font-semibold">Additional Screening Questions</span>
                {extraOpen ? <ChevronUp /> : <ChevronDown />}
              </button>
              {extraOpen ? (
                <textarea
                  className="mt-3 min-h-24 w-full rounded-2xl border border-[#E5E7EB] p-3 text-sm outline-none focus:ring-2 focus:ring-[#2338A0]"
                  placeholder={"One per line: Question | Answer"}
                  defaultValue={Object.entries(draft.screening.additional_answers)
                    .map(([question, answer]) => `${question} | ${answer}`)
                    .join("\n")}
                  onBlur={(event) => {
                    const additional_answers: Record<string, string> = {};
                    for (const line of event.target.value.split("\n")) {
                      const [question, ...rest] = line.split("|");
                      if (question?.trim() && rest.join("|").trim()) additional_answers[question.trim()] = rest.join("|").trim();
                    }
                    screen({ additional_answers });
                  }}
                />
              ) : (
                <p className="mt-1 text-sm text-[#6B7280]">These questions are less often asked. Answering them makes applications more complete.</p>
              )}
            </section>
          </div>
        ) : null}

        {step === 3 ? (
          <div className="space-y-6">
            <p className="font-semibold">Choose how JobCopilot works for you:</p>
            {(
              [
                ["manual_review", "Auto-Save & Manual Review", "Your copilot auto-fills application forms but does not submit them. You can review jobs and answers before submitting."],
                ["full_auto", "Full Auto-Apply", "Your copilot auto-fills and automatically submits applications."],
              ] as const
            ).map(([id, title, body]) => (
              <label
                key={id}
                className={`flex cursor-pointer gap-3 rounded-2xl border p-4 ${
                  draft.apply_mode === id ? "border-[#2338A0] bg-[#F4F6FF]" : "border-[#E5E7EB]"
                }`}
              >
                <input
                  type="radio"
                  name="apply_mode"
                  checked={draft.apply_mode === id}
                  onChange={() => patch({ apply_mode: id })}
                  className="mt-1 accent-[#2338A0]"
                />
                <span>
                  <span className="font-semibold">{title}: </span>
                  <span className="text-sm text-[#4B5563]">{body}</span>
                  {id === "manual_review" ? <span className="mt-1 block text-sm text-[#E53935]">Recommended for new users</span> : null}
                </span>
              </label>
            ))}
            <label className="block text-sm">
              <span className="mb-1 block font-medium">Daily application cap</span>
              <input
                type="number"
                min={1}
                max={50}
                value={draft.daily_application_cap}
                onChange={(event) => patch({ daily_application_cap: Number(event.target.value) || 20 })}
                className="h-11 w-28 rounded-full border border-[#E5E7EB] px-4 outline-none focus:ring-2 focus:ring-[#2338A0]"
              />
            </label>
            <section>
              <button type="button" className="flex w-full items-start justify-between gap-4 text-left" onClick={() => setWritingOpen((open) => !open)}>
                <span className="min-w-0 flex-1">
                  <span className="block font-semibold">Writing Style</span>
                  <span className="mt-1 block text-sm text-[#6B7280]">Personalize how your copilot answers application questions.</span>
                </span>
                {writingOpen ? <ChevronUp /> : <ChevronDown />}
              </button>
              {writingOpen ? (
                <textarea
                  value={draft.writing_style}
                  onChange={(event) => patch({ writing_style: event.target.value })}
                  placeholder="Warm, concise, and specific. First person. No filler."
                  className="mt-3 min-h-24 w-full rounded-2xl border border-[#E5E7EB] p-3 text-sm outline-none focus:ring-2 focus:ring-[#2338A0]"
                />
              ) : null}
            </section>
            <ul className="space-y-2 text-sm text-[#374151]">
              <li>✓ Your copilot will filter live jobs that match your search criteria, then will search for new jobs every few hours.</li>
              <li>✓ Based on the information you gave in the previous step, your copilot will answer screening questions on your behalf.</li>
              <li>✓ Your copilot will not reapply to jobs that it previously applied to.</li>
            </ul>
          </div>
        ) : null}

        {error ? <p className="mt-4 text-sm text-[#E53935]">{error}</p> : null}
      </div>
      <div className="mt-6 flex flex-wrap items-center justify-between gap-3">
        <button
          type="button"
          onClick={() => (step === 0 ? router.push("/copilots") : setStep((value) => value - 1))}
          className="rounded-full border border-[#E53935] px-5 py-2.5 text-sm font-medium text-[#E53935]"
        >
          Back
        </button>
        <div className="flex gap-2">
          {step === 2 ? (
            <button type="button" disabled={pending} onClick={() => void save(true)} className="rounded-full border border-[#E5E7EB] px-5 py-2.5 text-sm">
              Save & Close
            </button>
          ) : null}
          {step < 3 ? (
            <button
              type="button"
              onClick={() => setStep((value) => value + 1)}
              className="rounded-full bg-[#E53935] px-5 py-2.5 text-sm font-medium text-white hover:bg-[#C62828]"
            >
              {step === 2 ? "Next: Final Configuration" : "Next"}
            </button>
          ) : (
            <button
              type="button"
              disabled={pending}
              onClick={() => void save(false)}
              className="rounded-full bg-[#E53935] px-5 py-2.5 text-sm font-medium text-white hover:bg-[#C62828] disabled:opacity-60"
            >
              {pending ? "Saving…" : "Save Configuration"}
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
