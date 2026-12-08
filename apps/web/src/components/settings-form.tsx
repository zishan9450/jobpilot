"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { createClient } from "@/lib/supabase/client";
import { openAiKeySchema, preferencesSchema, splitList } from "@/lib/validation";

export function SettingsForm({
  userId,
  preferences,
  notifyEmail,
  hint,
}: {
  userId: string;
  preferences: {
    titles: string[];
    locations: string[];
    remote: "remote" | "hybrid" | "onsite" | "any";
    salary_floor: number | null;
    dealbreakers: string[];
    exclude_companies: string[];
    daily_application_cap: number;
    auto_apply: boolean;
    min_score: number;
  };
  notifyEmail: boolean;
  hint: string | null;
}) {
  const router = useRouter();
  const [cap, setCap] = useState(preferences.daily_application_cap);
  const [autoApply, setAutoApply] = useState(preferences.auto_apply);
  const [notify, setNotify] = useState(notifyEmail);
  const [titles, setTitles] = useState(preferences.titles.join(", "));
  const [apiKey, setApiKey] = useState("");
  const [keyHint, setKeyHint] = useState(hint);
  const [confirmDelete, setConfirmDelete] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);

  async function savePreferences() {
    setError(null);
    const parsed = preferencesSchema.safeParse({
      titles: splitList(titles),
      locations: preferences.locations,
      remote: preferences.remote,
      salary_floor: preferences.salary_floor,
      dealbreakers: preferences.dealbreakers,
      exclude_companies: preferences.exclude_companies,
      daily_application_cap: cap,
      auto_apply: autoApply,
      max_years_required: null,
      min_score: preferences.min_score,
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
      })
      .eq("user_id", userId);
    const profile = await supabase.from("profiles").update({ notify_email: notify }).eq("user_id", userId);
    if (prefs.error || profile.error) setError(prefs.error?.message ?? profile.error?.message ?? "Save failed");
    else {
      setMessage("Saved.");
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
    const body = (await response.json()) as { hint?: string; error?: string };
    if (!response.ok) setError(body.error ?? "Could not store the key");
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
        <h2 className="font-serif text-2xl">Applying</h2>
        <Label>Titles</Label>
        <Input value={titles} onChange={(event) => setTitles(event.target.value)} />
        <Label>Daily cap</Label>
        <Input type="number" min={1} max={25} value={cap} onChange={(event) => setCap(Number(event.target.value))} />
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={autoApply} onChange={(event) => setAutoApply(event.target.checked)} />
          Auto-apply (off by default)
        </label>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={notify} onChange={(event) => setNotify(event.target.checked)} />
          Email me when packets are ready
        </label>
        <Button onClick={() => void savePreferences()}>Save</Button>
      </section>
      <section className="space-y-3">
        <h2 className="font-serif text-2xl">OpenAI key</h2>
        <p className="text-sm text-muted-foreground">
          Optional. Stored encrypted. Leave it empty to use the platform key and the monthly quota. Current hint: {keyHint ?? "none"}.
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
        <h2 className="font-serif text-2xl">Delete account</h2>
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
