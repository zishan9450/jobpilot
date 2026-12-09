"use client";

import { useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";

type Standing = {
  links: Record<string, string>;
  notice_period: string;
  relocate: Record<string, boolean>;
  pronouns: string;
  years_experience: string;
  current_ctc: string;
  expected_ctc: string;
  ctc_currency: string;
  india_authorized: string;
  other_authorization: string;
  sponsorship: string;
  demographic: Record<string, string>;
  current_company: string;
  current_title: string;
  work_from_office_ok: string;
};

const EMPTY: Standing = {
  links: {},
  notice_period: "",
  relocate: {},
  pronouns: "",
  years_experience: "",
  current_ctc: "",
  expected_ctc: "",
  ctc_currency: "INR",
  india_authorized: "",
  other_authorization: "",
  sponsorship: "",
  demographic: {},
  current_company: "",
  current_title: "",
  work_from_office_ok: "",
};

export function StandingAnswersForm() {
  const [form, setForm] = useState<Standing>(EMPTY);
  const [cities, setCities] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);

  useEffect(() => {
    void fetch("/api/settings/standing")
      .then(async (response) => {
        if (!response.ok) return;
        const body = (await response.json()) as Standing;
        setForm({ ...EMPTY, ...body, links: body.links ?? {}, demographic: body.demographic ?? {}, relocate: body.relocate ?? {} });
        setCities(
          Object.entries(body.relocate ?? {})
            .filter(([, willing]) => willing)
            .map(([city]) => city)
            .join(", "),
        );
      })
      .catch(() => setError("Could not load saved answers"));
  }, []);

  function setDemographic(key: string, value: string) {
    setForm({ ...form, demographic: { ...form.demographic, [key]: value } });
  }

  async function save() {
    setError(null);
    const relocate: Record<string, boolean> = {};
    for (const city of cities.split(",").map((item) => item.trim()).filter(Boolean)) {
      relocate[city] = true;
    }
    const response = await fetch("/api/settings/standing", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ...form, relocate }),
    });
    const body = (await response.json()) as { error?: string; detail?: string };
    if (!response.ok) setError(body.error ?? body.detail ?? "Could not save");
    else setMessage("Saved. Sensitive answers are encrypted on the worker and are not sent to the model.");
  }

  return (
    <div className="space-y-4">
      <div className="grid gap-3 sm:grid-cols-2">
        <div>
          <Label>LinkedIn</Label>
          <Input value={form.links.linkedin ?? ""} onChange={(event) => setForm({ ...form, links: { ...form.links, linkedin: event.target.value } })} />
        </div>
        <div>
          <Label>GitHub</Label>
          <Input value={form.links.github ?? ""} onChange={(event) => setForm({ ...form, links: { ...form.links, github: event.target.value } })} />
        </div>
        <div>
          <Label>Portfolio</Label>
          <Input value={form.links.portfolio ?? ""} onChange={(event) => setForm({ ...form, links: { ...form.links, portfolio: event.target.value } })} />
        </div>
        <div>
          <Label>Naukri URL</Label>
          <Input value={form.links.naukri ?? ""} onChange={(event) => setForm({ ...form, links: { ...form.links, naukri: event.target.value } })} />
        </div>
        <div className="sm:col-span-2">
          <Label>Other URL</Label>
          <Input value={form.links.other ?? ""} onChange={(event) => setForm({ ...form, links: { ...form.links, other: event.target.value } })} />
        </div>
      </div>
      <div className="grid gap-3 sm:grid-cols-2">
        <div>
          <Label>Current company</Label>
          <Input value={form.current_company} onChange={(event) => setForm({ ...form, current_company: event.target.value })} />
        </div>
        <div>
          <Label>Current title</Label>
          <Input value={form.current_title} onChange={(event) => setForm({ ...form, current_title: event.target.value })} />
        </div>
      </div>
      <div className="grid gap-3 sm:grid-cols-3">
        <div>
          <Label>Current CTC</Label>
          <Input value={form.current_ctc} onChange={(event) => setForm({ ...form, current_ctc: event.target.value })} />
        </div>
        <div>
          <Label>Expected CTC</Label>
          <Input value={form.expected_ctc} onChange={(event) => setForm({ ...form, expected_ctc: event.target.value })} />
        </div>
        <div>
          <Label>Currency</Label>
          <Input value={form.ctc_currency} onChange={(event) => setForm({ ...form, ctc_currency: event.target.value })} />
        </div>
      </div>
      <div>
        <Label>Notice period</Label>
        <Input value={form.notice_period} onChange={(event) => setForm({ ...form, notice_period: event.target.value })} />
      </div>
      <div className="grid gap-3 sm:grid-cols-3">
        <div>
          <Label>Authorised to work in India</Label>
          <Input value={form.india_authorized} onChange={(event) => setForm({ ...form, india_authorized: event.target.value })} placeholder="Yes or No" />
        </div>
        <div>
          <Label>Other work authorisation</Label>
          <Input value={form.other_authorization} onChange={(event) => setForm({ ...form, other_authorization: event.target.value })} />
        </div>
        <div>
          <Label>Sponsorship needed</Label>
          <Input value={form.sponsorship} onChange={(event) => setForm({ ...form, sponsorship: event.target.value })} placeholder="Yes or No" />
        </div>
      </div>
      <div>
        <Label>Willing to relocate (cities)</Label>
        <Input value={cities} onChange={(event) => setCities(event.target.value)} placeholder="Pune, Hyderabad, or Yes" />
      </div>
      <div>
        <Label>Able to work from the office</Label>
        <Input
          value={form.work_from_office_ok}
          onChange={(event) => setForm({ ...form, work_from_office_ok: event.target.value })}
          placeholder="Yes or No"
        />
      </div>
      <div className="grid gap-3 sm:grid-cols-2">
        <div>
          <Label>Preferred pronouns (optional)</Label>
          <Input value={form.pronouns} onChange={(event) => setForm({ ...form, pronouns: event.target.value })} />
        </div>
        <div>
          <Label>Years of experience</Label>
          <Input value={form.years_experience} onChange={(event) => setForm({ ...form, years_experience: event.target.value })} />
        </div>
      </div>
      <div>
        <Label>Demographic default</Label>
        <Textarea
          value={form.demographic.default ?? ""}
          onChange={(event) => setDemographic("default", event.target.value)}
          placeholder="Prefer not to say"
        />
        <label className="mt-2 flex items-center gap-2 text-sm">
          <input
            type="checkbox"
            checked={(form.demographic.decline ?? "") === "yes"}
            onChange={(event) => setDemographic("decline", event.target.checked ? "yes" : "")}
          />
          Prefer not to say / decline to self-identify
        </label>
      </div>
      <Button onClick={() => void save()}>Save answers</Button>
      {message ? <p className="text-sm">{message}</p> : null}
      {error ? <p className="text-sm text-destructive">{error}</p> : null}
    </div>
  );
}
