"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  applyModeFromAutoSubmit,
  copilotsOutOfSync,
  modeLabelFor,
  type CopilotModeRow,
} from "@/lib/apply-mode";
import { enqueueEvaluations, enqueueWork } from "@/lib/enqueue";
import { createClient } from "@/lib/supabase/client";
import { minuteKey } from "@/lib/utils";
import { openAiKeySchema, preferencesSchema, splitList } from "@/lib/validation";

export function SettingsForm({
  userId,
  preferences,
  notifyEmail,
  copilots = [],
}: {
  userId: string;
  copilots?: CopilotModeRow[];
  preferences: {
    titles: string[];
    locations: string[];
    remote: "remote" | "hybrid" | "onsite" | "any";
    salary_floor: number | null;
    salary_currency: string;
    seniority: string[];
    dealbreakers: string[];
    exclude_companies: string[];
    daily_application_cap: number;
    auto_apply: boolean;
    auto_submit: boolean;
    auto_submit_min_score: number;
    auto_submit_strong_only: boolean;
    auto_submit_min_label: "strong" | "partial";
    auto_submit_allow_llm_answers: boolean;
    timezone: string;
    company_cooldown_days: number;
    ats_allowlist: Array<"greenhouse" | "ashby" | "lever">;
    pause_all: boolean;
    min_score: number;
    prepare_min_score: number;
  };
  notifyEmail: boolean;
}) {
  const router = useRouter();
  const [cap, setCap] = useState(preferences.daily_application_cap);
  const [salary, setSalary] = useState(preferences.salary_floor?.toString() ?? "");
  const [currency, setCurrency] = useState(preferences.salary_currency || "INR");
  const [internships, setInternships] = useState(preferences.seniority.some((item) => item.toLowerCase().includes("intern")));
  const [autoApply, setAutoApply] = useState(preferences.auto_apply);
  const [autoSubmit, setAutoSubmit] = useState(preferences.auto_submit);
  const [submitScore, setSubmitScore] = useState(preferences.auto_submit_min_score);
  const [minLabel, setMinLabel] = useState<"strong" | "partial">(
    preferences.auto_submit_strong_only ? "strong" : preferences.auto_submit_min_label,
  );
  const [allowLlm, setAllowLlm] = useState(preferences.auto_submit_allow_llm_answers);
  const [timezone, setTimezone] = useState(preferences.timezone || "Asia/Kolkata");
  const [prepareScore, setPrepareScore] = useState(preferences.prepare_min_score);
  const [cooldown, setCooldown] = useState(preferences.company_cooldown_days);
  const [pauseAll, setPauseAll] = useState(preferences.pause_all);
  const [allowlist, setAllowlist] = useState(preferences.ats_allowlist);
  const [notify, setNotify] = useState(notifyEmail);
  const [titles, setTitles] = useState(preferences.titles.join(", "));
  const [apiKey, setApiKey] = useState("");
  const [keyHint, setKeyHint] = useState<string | null>(null);
  const [hintReady, setHintReady] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const mismatched = copilotsOutOfSync(autoSubmit, copilots);

  useEffect(() => {
    const controller = new AbortController();
    void (async () => {
      try {
        const response = await fetch("/api/settings/openai-key", { signal: controller.signal });
        if (!response.ok) return;
        const body = (await response.json()) as { hint?: string | null };
        setKeyHint(body.hint ?? null);
      } catch {
        if (controller.signal.aborted) return;
        setKeyHint(null);
      } finally {
        if (!controller.signal.aborted) setHintReady(true);
      }
    })();
    return () => controller.abort();
  }, []);

  async function savePreferences() {
    setError(null);
    const parsed = preferencesSchema.safeParse({
      titles: splitList(titles),
      locations: preferences.locations,
      remote: preferences.remote,
      salary_floor: salary.trim() ? Number(salary) : null,
      salary_currency: currency,
      seniority: internships ? ["intern"] : preferences.seniority.filter((item) => !item.toLowerCase().includes("intern")),
      dealbreakers: preferences.dealbreakers,
      exclude_companies: preferences.exclude_companies,
      daily_application_cap: cap,
      auto_apply: autoApply,
      auto_submit: autoSubmit,
      auto_submit_min_score: submitScore,
      auto_submit_strong_only: minLabel === "strong",
      auto_submit_min_label: minLabel,
      auto_submit_allow_llm_answers: allowLlm,
      timezone,
      company_cooldown_days: cooldown,
      ats_allowlist: allowlist,
      pause_all: pauseAll,
      max_years_required: null,
      min_score: preferences.min_score,
      prepare_min_score: prepareScore,
      notify_email: notify,
    });
    if (!parsed.success) {
      setError(parsed.error.issues[0]?.message ?? "Check the settings");
      return;
    }
    const supabase = createClient();
    const prefs = await supabase
      .from("preferences")
      .update({
        titles: parsed.data.titles,
        daily_application_cap: parsed.data.daily_application_cap,
        auto_apply: parsed.data.auto_apply,
        auto_submit: parsed.data.auto_submit,
        auto_submit_min_score: parsed.data.auto_submit_min_score,
        auto_submit_strong_only: parsed.data.auto_submit_strong_only,
        auto_submit_min_label: parsed.data.auto_submit_min_label,
        auto_submit_allow_llm_answers: parsed.data.auto_submit_allow_llm_answers,
        timezone: parsed.data.timezone,
        company_cooldown_days: parsed.data.company_cooldown_days,
        ats_allowlist: parsed.data.ats_allowlist,
        pause_all: parsed.data.pause_all,
        prepare_min_score: parsed.data.prepare_min_score,
        salary_floor: parsed.data.salary_floor,
        salary_currency: parsed.data.salary_currency,
        seniority: parsed.data.seniority,
      })
      .eq("user_id", userId);
    const profile = await supabase.from("profiles").update({ notify_email: notify }).eq("user_id", userId);
    const applyMode = applyModeFromAutoSubmit(parsed.data.auto_submit);
    const shouldSyncCopilots =
      parsed.data.auto_submit !== preferences.auto_submit || copilotsOutOfSync(parsed.data.auto_submit, copilots).length > 0;
    const copilotSync = shouldSyncCopilots
      ? await supabase.from("copilots").update({ apply_mode: applyMode }).eq("user_id", userId)
      : { error: null };
    if (prefs.error || profile.error || copilotSync.error) {
      setError(prefs.error?.message ?? profile.error?.message ?? copilotSync.error?.message ?? "Save failed");
    } else {
      try {
        await Promise.all([
          enqueueWork("refresh", { rescore: true }, minuteKey("rescore", userId)),
          enqueueEvaluations(),
        ]);
      } catch (err) {
        setError(err instanceof Error ? err.message : "Saved, but rescore was not queued");
        return;
      }
      setMessage("Saved. Jobs will be rescored.");
      router.refresh();
    }
  }

  async function saveKey() {
    setError(null);
    const parsed = openAiKeySchema.safeParse({ api_key: apiKey });
    if (!parsed.success) {
      setError(parsed.error.issues[0]?.message ?? "Check the key");
      return;
    }
    const response = await fetch("/api/settings/openai-key", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ api_key: parsed.data.api_key }),
    });
    const body = (await response.json()) as { hint?: string; error?: string; detail?: string };
    if (!response.ok) setError(body.error ?? body.detail ?? "Could not store the key");
    else {
      setKeyHint(body.hint ?? null);
      setApiKey("");
      setMessage("Key stored. It is encrypted and not shown again.");
    }
  }

  async function clearKey() {
    const response = await fetch("/api/settings/openai-key", { method: "DELETE" });
    if (!response.ok) setError("Could not remove the key");
    else {
      setKeyHint(null);
      setMessage("Platform key will be used, within your monthly cap.");
    }
  }

  async function deleteAccount() {
    if (confirmDelete !== "DELETE") {
      setError("Type DELETE to remove the account");
      return;
    }
    const response = await fetch("/api/account", { method: "DELETE" });
    if (!response.ok) {
      const body = (await response.json()) as { error?: string };
      setError(body.error ?? "Could not delete the account");
      return;
    }
    window.location.href = "/";
  }

  return (
    <div className="space-y-8">
      <section className="space-y-3">
        <h2 className="font-bold tracking-tight text-2xl">Applying</h2>
        <Label>Titles</Label>
        <Input value={titles} onChange={(event) => setTitles(event.target.value)} />
        <div className="grid gap-3 sm:grid-cols-[8rem_1fr]">
          <div>
            <Label>Currency</Label>
            <select
              className="mt-1 h-10 w-full rounded-md border border-input bg-card px-3 text-sm"
              value={currency}
              onChange={(event) => setCurrency(event.target.value)}
            >
              {["INR", "USD", "EUR", "GBP", "SGD", "AED"].map((code) => (
                <option key={code} value={code}>
                  {code}
                </option>
              ))}
            </select>
          </div>
          <div>
            <Label>Salary floor (yearly)</Label>
            <Input inputMode="numeric" value={salary} onChange={(event) => setSalary(event.target.value)} />
          </div>
        </div>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={internships} onChange={(event) => setInternships(event.target.checked)} />
          Include internships
        </label>
        <Label>Only prepare matches at or above</Label>
        <Input
          type="number"
          min={0}
          max={1}
          step={0.01}
          value={prepareScore}
          onChange={(event) => setPrepareScore(Number(event.target.value))}
        />
        <Label>Daily cap</Label>
        <Input type="number" min={1} max={25} value={cap} onChange={(event) => setCap(Number(event.target.value))} />
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={autoApply} onChange={(event) => setAutoApply(event.target.checked)} />
          Auto-prepare dry runs
        </label>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={autoSubmit} onChange={(event) => setAutoSubmit(event.target.checked)} />
          Auto-submit when every gate passes
        </label>
        <p className="text-sm text-muted-foreground">
          Saving Auto-submit also sets each copilot to {autoSubmit ? "Full Auto-Apply" : "Auto-Save & Manual Review"}.
          The worker follows the copilot apply mode, so this toggle and those copilots stay aligned.
        </p>
        {copilots.length ? (
          <ul className="space-y-1 text-sm">
            {copilots.map((copilot) => (
              <li key={copilot.id ?? copilot.name} className="flex flex-wrap justify-between gap-2 rounded-xl bg-[#F8F9FD] px-3 py-2">
                <span>{copilot.name || "Copilot"}</span>
                <span className="text-[#6B7280]">
                  {copilot.status} · {modeLabelFor(copilot.apply_mode)}
                </span>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-sm text-muted-foreground">No copilots yet. Onboarding creates one from this Auto-submit choice.</p>
        )}
        {mismatched.length ? (
          <p className="text-sm text-[#E53935]">
            Auto-submit is {autoSubmit ? "on" : "off"}, but {mismatched.length} active copilot
            {mismatched.length === 1 ? " is" : "s are"} still in a different apply mode. Save to sync them.
          </p>
        ) : null}
        <Label>Auto-submit matches</Label>
        <select
          className="mt-1 h-10 w-full rounded-md border border-input bg-card px-3 text-sm"
          value={minLabel}
          onChange={(event) => setMinLabel(event.target.value === "strong" ? "strong" : "partial")}
        >
          <option value="partial">Strong and partial</option>
          <option value="strong">Strong only</option>
        </select>
        <Label>Timezone</Label>
        <Input value={timezone} onChange={(event) => setTimezone(event.target.value)} />
        <p className="text-sm text-muted-foreground">
          Auto-submit is spread from 09:00 to 21:00 in this timezone. At most one application per company per day.
        </p>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={allowLlm} onChange={(event) => setAllowLlm(event.target.checked)} />
          Allow LLM answers on auto-submit
        </label>
        <Label>Auto-submit minimum score</Label>
        <Input type="number" min={0} max={1} step={0.01} value={submitScore} onChange={(event) => setSubmitScore(Number(event.target.value))} />
        <Label>Days between applications to the same company</Label>
        <Input type="number" min={1} max={365} value={cooldown} onChange={(event) => setCooldown(Number(event.target.value))} />
        <div className="flex flex-wrap gap-3 text-sm">
          {(["greenhouse", "ashby", "lever"] as const).map((ats) => (
            <label key={ats} className="flex items-center gap-2">
              <input
                type="checkbox"
                checked={allowlist.includes(ats)}
                onChange={(event) =>
                  setAllowlist(event.target.checked ? [...allowlist, ats] : allowlist.filter((item) => item !== ats))
                }
              />
              {ats}
            </label>
          ))}
        </div>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={pauseAll} onChange={(event) => setPauseAll(event.target.checked)} />
          Pause all submission
        </label>
        <p className="text-sm text-muted-foreground">
          Auto-submit also needs JOBPILOT_ALLOW_LIVE_SUBMIT=1 on the worker. Approve and type SUBMIT still sends one application yourself.
        </p>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={notify} onChange={(event) => setNotify(event.target.checked)} />
          Email me when packets are ready
        </label>
        <Button onClick={() => void savePreferences()}>Save</Button>
      </section>
      <section className="space-y-3">
        <h2 className="font-bold tracking-tight text-2xl">OpenAI key</h2>
        <p className="text-sm text-muted-foreground">
          Optional. Stored encrypted. Leave it empty to use the platform key and the monthly quota. Current hint: {hintReady ? (keyHint ?? "none") : "…"}.
        </p>
        <Input type="password" autoComplete="off" value={apiKey} onChange={(event) => setApiKey(event.target.value)} placeholder="sk-…" />
        <div className="flex gap-2">
          <Button variant="outline" onClick={() => void saveKey()}>
            Save key
          </Button>
          <Button variant="ghost" onClick={() => void clearKey()}>
            Remove key
          </Button>
        </div>
      </section>
      <section className="space-y-3">
        <h2 className="font-bold tracking-tight text-2xl">Delete account</h2>
        <p className="text-sm text-muted-foreground">
          Removes your profile, resumes, facts, applications, answers, and sign-in. Shared job postings stay, because they are not yours.
        </p>
        <Input value={confirmDelete} onChange={(event) => setConfirmDelete(event.target.value)} placeholder="DELETE" />
        <Button variant="destructive" onClick={() => void deleteAccount()}>
          Delete everything
        </Button>
      </section>
      {message ? <p className="text-sm">{message}</p> : null}
      {error ? <p className="text-sm text-destructive">{error}</p> : null}
    </div>
  );
}
