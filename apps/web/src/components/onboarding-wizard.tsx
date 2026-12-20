"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { enqueueWork } from "@/lib/enqueue";
import { createClient } from "@/lib/supabase/client";
import { minuteKey } from "@/lib/utils";
import { factsSchema, preferencesSchema, splitList, type FactsInput } from "@/lib/validation";

type RoleDraft = {
  company: string;
  title: string;
  start: string;
  end: string;
  location: string;
  bullets: string;
};

type FactRow = {
  id: string;
  skills: string[] | null;
  experience: Array<{
    company?: string;
    title?: string;
    start?: string;
    end?: string;
    location?: string;
    bullets?: Array<{ text?: string }>;
  }> | null;
  projects: unknown;
  education: unknown;
  extraction_status: string;
  source_text: string | null;
};

function rolesFromFacts(facts: FactRow | null): RoleDraft[] {
  const rows = facts?.experience ?? [];
  if (!rows.length) return [{ company: "", title: "", start: "", end: "", location: "", bullets: "" }];
  return rows.map((role) => ({
    company: role.company ?? "",
    title: role.title ?? "",
    start: role.start ?? "",
    end: role.end ?? "",
    location: role.location ?? "",
    bullets: (role.bullets ?? []).map((bullet) => bullet.text ?? "").filter(Boolean).join("\n"),
  }));
}

export function OnboardingWizard({
  userId,
  email,
  step,
  profile,
  facts,
}: {
  userId: string;
  email: string;
  step: string;
  profile: { full_name: string; phone: string; location: string; headline: string };
  facts: FactRow | null;
}) {
  const router = useRouter();
  const [phase, setPhase] = useState(step === "done" ? "preferences" : step);
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);
  const [resumeId, setResumeId] = useState<string | null>(null);
  const [liveFacts, setLiveFacts] = useState<FactRow | null>(facts);
  const [name, setName] = useState(profile.full_name);
  const [phone, setPhone] = useState(profile.phone);
  const [location, setLocation] = useState(profile.location);
  const [headline, setHeadline] = useState(profile.headline);
  const [skills, setSkills] = useState((facts?.skills ?? []).join(", "));
  const [roles, setRoles] = useState<RoleDraft[]>(rolesFromFacts(facts));
  const [titles, setTitles] = useState("Data Engineer");
  const [locations, setLocations] = useState(profile.location);
  const [remote, setRemote] = useState<"remote" | "hybrid" | "onsite" | "any">("any");
  const [salary, setSalary] = useState("");
  const [currency, setCurrency] = useState("INR");
  const [internships, setInternships] = useState(false);
  const [dealbreakers, setDealbreakers] = useState("");
  const [exclude, setExclude] = useState("");
  const [cap, setCap] = useState(5);
  const [autoApply, setAutoApply] = useState(false);
  const [autoSubmit, setAutoSubmit] = useState(false);

  useEffect(() => {
    if (!resumeId || phase !== "resume") return;
    const timer = setInterval(async () => {
      const supabase = createClient();
      const { data } = await supabase
        .from("profile_facts")
        .select("id, skills, experience, projects, education, extraction_status, source_text")
        .eq("resume_id", resumeId)
        .order("created_at", { ascending: false })
        .limit(1)
        .maybeSingle();
      if (data?.extraction_status === "ready") {
        const next = data as FactRow;
        setLiveFacts(next);
        setSkills((next.skills ?? []).join(", "));
        setRoles(rolesFromFacts(next));
        setPhase("facts");
        clearInterval(timer);
      }
    }, 2000);
    return () => clearInterval(timer);
  }, [resumeId, phase]);

  async function upload(file: File) {
    setPending(true);
    setError(null);
    try {
      const supabase = createClient();
      const path = `${userId}/${crypto.randomUUID()}.pdf`;
      const uploaded = await supabase.storage.from("resumes").upload(path, file, { contentType: "application/pdf" });
      if (uploaded.error) throw new Error(uploaded.error.message);
      const inserted = await supabase
        .from("resumes")
        .insert({ user_id: userId, storage_path: path, filename: file.name, label: "Primary", is_primary: true })
        .select("id")
        .single();
      if (inserted.error || !inserted.data) throw new Error(inserted.error?.message ?? "Could not save the resume");
      await enqueueWork("extract_resume", { resume_id: inserted.data.id }, `extract:${inserted.data.id}`);
      setResumeId(inserted.data.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Upload failed");
    } finally {
      setPending(false);
    }
  }

  async function lockFacts() {
    setPending(true);
    setError(null);
    const payload: FactsInput = {
      full_name: name,
      email,
      phone,
      location,
      headline,
      skills: splitList(skills),
      experience: roles.map((role) => ({
        ...role,
        bullets: role.bullets
          .split("\n")
          .map((text) => text.trim())
          .filter(Boolean)
          .map((text) => ({ text })),
      })),
      projects: [],
      education: [],
    };
    const parsed = factsSchema.safeParse(payload);
    if (!parsed.success) {
      setError(parsed.error.issues[0]?.message ?? "Check the facts");
      setPending(false);
      return;
    }
    try {
      const supabase = createClient();
      const profileUpdate = await supabase
        .from("profiles")
        .update({
          full_name: parsed.data.full_name,
          email: parsed.data.email,
          phone: parsed.data.phone,
          location: parsed.data.location,
          headline: parsed.data.headline,
          onboarding_step: "preferences",
        })
        .eq("user_id", userId);
      if (profileUpdate.error) throw new Error(profileUpdate.error.message);
      if (liveFacts?.id) {
        const factUpdate = await supabase
          .from("profile_facts")
          .update({
            skills: parsed.data.skills,
            experience: parsed.data.experience,
            projects: parsed.data.projects,
            education: parsed.data.education,
            locked: true,
            locked_at: new Date().toISOString(),
          })
          .eq("id", liveFacts.id);
        if (factUpdate.error) throw new Error(factUpdate.error.message);
      } else {
        const factInsert = await supabase.from("profile_facts").insert({
          user_id: userId,
          skills: parsed.data.skills,
          experience: parsed.data.experience,
          projects: parsed.data.projects,
          education: parsed.data.education,
          locked: true,
          locked_at: new Date().toISOString(),
          extraction_status: "ready",
        });
        if (factInsert.error) throw new Error(factInsert.error.message);
      }
      setPhase("preferences");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not lock facts");
    } finally {
      setPending(false);
    }
  }

  async function savePreferences() {
    setPending(true);
    setError(null);
    const parsed = preferencesSchema.safeParse({
      titles: splitList(titles),
      locations: splitList(locations),
      remote,
      salary_floor: salary.trim() ? Number(salary) : null,
      salary_currency: currency,
      seniority: internships ? ["intern"] : [],
      dealbreakers: splitList(dealbreakers),
      include_companies: [],
      exclude_companies: splitList(exclude),
      daily_application_cap: cap,
      auto_apply: autoApply,
      auto_submit: autoSubmit,
      max_years_required: null,
      min_score: 0.28,
      notify_email: true,
    });
    if (!parsed.success) {
      setError(parsed.error.issues[0]?.message ?? "Check preferences");
      setPending(false);
      return;
    }
    try {
      const supabase = createClient();
      const saved = await supabase
        .from("preferences")
        .update({
          titles: parsed.data.titles,
          locations: parsed.data.locations,
          remote: parsed.data.remote,
          salary_floor: parsed.data.salary_floor,
          salary_currency: parsed.data.salary_currency,
          seniority: parsed.data.seniority,
          dealbreakers: parsed.data.dealbreakers,
          exclude_companies: parsed.data.exclude_companies,
          daily_application_cap: parsed.data.daily_application_cap,
          auto_apply: parsed.data.auto_apply,
          auto_submit: parsed.data.auto_submit,
          min_score: parsed.data.min_score,
        })
        .eq("user_id", userId);
      if (saved.error) throw new Error(saved.error.message);
      const stepped = await supabase.from("profiles").update({ onboarding_step: "done" }).eq("user_id", userId);
      if (stepped.error) throw new Error(stepped.error.message);
      const seeded = await supabase.rpc("ensure_default_copilot");
      if (seeded.error) throw new Error(seeded.error.message);
      await enqueueWork("refresh", { rescore: true }, minuteKey("refresh", userId));
      router.push("/copilots");
      router.refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save preferences");
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="mx-auto max-w-2xl">
      <p className="text-sm text-muted-foreground">Step {phase === "resume" ? "1" : phase === "facts" ? "2" : "3"} of 3</p>
      <h1 className="mt-1 font-bold tracking-tight text-4xl">Set up your profile</h1>
      {phase === "resume" ? (
        <section className="mt-6 space-y-4">
          <p className="text-sm text-muted-foreground">
            Upload a PDF. We extract only wording that appears in the file, then you correct it. That correction is the fact lock.
          </p>
          <Input
            type="file"
            accept="application/pdf"
            disabled={pending}
            onChange={(event) => {
              const file = event.target.files?.[0];
              if (file) void upload(file);
            }}
          />
          {resumeId ? <p className="text-sm">Reading the resume… this usually takes a few seconds.</p> : null}
          <Button type="button" variant="outline" onClick={() => setPhase("facts")}>
            Enter facts myself
          </Button>
        </section>
      ) : null}
      {phase === "facts" ? (
        <section className="mt-6 space-y-4">
          {liveFacts?.source_text ? (
            <p className="text-sm text-muted-foreground">
              Review every line. Bullets you keep are copied into tailored resumes verbatim.
            </p>
          ) : (
            <p className="text-sm text-muted-foreground">Add at least one role. Without an API key, extraction only keeps skills it can see in the text.</p>
          )}
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <Label>Name</Label>
              <Input value={name} onChange={(event) => setName(event.target.value)} />
            </div>
            <div>
              <Label>Headline</Label>
              <Input value={headline} onChange={(event) => setHeadline(event.target.value)} />
            </div>
            <div>
              <Label>Phone</Label>
              <Input value={phone} onChange={(event) => setPhone(event.target.value)} />
            </div>
            <div>
              <Label>Location</Label>
              <Input value={location} onChange={(event) => setLocation(event.target.value)} />
            </div>
          </div>
          <div>
            <Label>Skills, comma separated</Label>
            <Input value={skills} onChange={(event) => setSkills(event.target.value)} />
          </div>
          {roles.map((role, index) => (
            <div key={index} className="space-y-2 rounded-lg border border-border bg-card p-4">
              <div className="grid gap-2 sm:grid-cols-2">
                <Input placeholder="Company" value={role.company} onChange={(event) => updateRole(index, { company: event.target.value })} />
                <Input placeholder="Title" value={role.title} onChange={(event) => updateRole(index, { title: event.target.value })} />
                <Input placeholder="Start" value={role.start} onChange={(event) => updateRole(index, { start: event.target.value })} />
                <Input placeholder="End" value={role.end} onChange={(event) => updateRole(index, { end: event.target.value })} />
              </div>
              <Textarea
                placeholder="One bullet per line"
                value={role.bullets}
                onChange={(event) => updateRole(index, { bullets: event.target.value })}
              />
            </div>
          ))}
          <Button type="button" variant="outline" onClick={() => setRoles([...roles, emptyRole()])}>
            Add a role
          </Button>
          <Button type="button" disabled={pending} onClick={() => void lockFacts()}>
            Lock these facts
          </Button>
        </section>
      ) : null}
      {phase === "preferences" ? (
        <section className="mt-6 space-y-4">
          <p className="text-sm text-muted-foreground">
            Auto-prepare stays off until you tick it. Auto-submit is a separate choice: it sets your first copilot to Full Auto-Apply or Manual Review.
            Live submission still needs the worker switch, daily cap, and the other safety checks.
          </p>
          <div>
            <Label>Target titles</Label>
            <Input value={titles} onChange={(event) => setTitles(event.target.value)} />
          </div>
          <div>
            <Label>Locations</Label>
            <Input value={locations} onChange={(event) => setLocations(event.target.value)} />
          </div>
          <div>
            <Label>Workplace</Label>
            <select
              className="mt-1 h-10 w-full rounded-md border border-input bg-card px-3 text-sm"
              value={remote}
              onChange={(event) => setRemote(event.target.value as typeof remote)}
            >
              <option value="any">Any</option>
              <option value="remote">Remote</option>
              <option value="hybrid">Hybrid</option>
              <option value="onsite">On-site</option>
            </select>
          </div>
          <div className="grid gap-3 sm:grid-cols-[8rem_1fr]">
            <div>
              <Label>Currency</Label>
              <select
                className="mt-1 h-10 w-full rounded-md border border-input bg-card px-3 text-sm"
                value={currency}
                onChange={(event) => setCurrency(event.target.value)}
              >
                <option value="INR">INR</option>
                <option value="USD">USD</option>
                <option value="EUR">EUR</option>
                <option value="GBP">GBP</option>
                <option value="SGD">SGD</option>
                <option value="AED">AED</option>
              </select>
            </div>
            <div>
              <Label>Salary floor (optional, yearly)</Label>
              <Input inputMode="numeric" value={salary} onChange={(event) => setSalary(event.target.value)} />
            </div>
          </div>
          <div>
            <Label>Dealbreakers</Label>
            <Input value={dealbreakers} onChange={(event) => setDealbreakers(event.target.value)} placeholder="night shift, clearance" />
          </div>
          <div>
            <Label>Companies to skip</Label>
            <Input value={exclude} onChange={(event) => setExclude(event.target.value)} />
          </div>
          <div>
            <Label>Daily application cap</Label>
            <Input type="number" min={1} max={25} value={cap} onChange={(event) => setCap(Number(event.target.value))} />
          </div>
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={internships} onChange={(event) => setInternships(event.target.checked)} />
            Include internships
          </label>
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={autoApply} onChange={(event) => setAutoApply(event.target.checked)} />
            Auto-prepare dry runs up to the daily cap (does not submit)
          </label>
          <fieldset className="space-y-2">
            <legend className="text-sm font-medium">How should your first copilot apply?</legend>
            <label className="flex items-start gap-2 text-sm">
              <input
                type="radio"
                name="apply_mode"
                className="mt-1"
                checked={!autoSubmit}
                onChange={() => setAutoSubmit(false)}
              />
              <span>
                <span className="font-medium">Auto-Save & Manual Review.</span> Prepare applications for you to approve. This is the default.
              </span>
            </label>
            <label className="flex items-start gap-2 text-sm">
              <input
                type="radio"
                name="apply_mode"
                className="mt-1"
                checked={autoSubmit}
                onChange={() => setAutoSubmit(true)}
              />
              <span>
                <span className="font-medium">Full Auto-Apply.</span> Turn on Auto-submit and seed the default copilot in full auto.
              </span>
            </label>
          </fieldset>
          <Button type="button" disabled={pending} onClick={() => void savePreferences()}>
            Save and find matches
          </Button>
        </section>
      ) : null}
      {error ? <p className="mt-4 text-sm text-destructive">{error}</p> : null}
    </div>
  );

  function updateRole(index: number, patch: Partial<RoleDraft>) {
    setRoles(roles.map((role, item) => (item === index ? { ...role, ...patch } : role)));
  }
}

function emptyRole(): RoleDraft {
  return { company: "", title: "", start: "", end: "", location: "", bullets: "" };
}
