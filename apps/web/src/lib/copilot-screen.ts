import { draftFromRow, emptyDraft, type CopilotDraft, type Screening } from "@/lib/copilots";

type ResumeRow = {
  storage_path: string;
  filename: string;
  mime_type: string | null;
  extracted_text: string | null;
  is_primary: boolean | null;
};

type FactRow = {
  skills: string[] | null;
  experience: unknown;
  source_text: string | null;
};

export function resumesForWizard(resumes: ResumeRow[], facts: FactRow | null) {
  const skills = facts?.skills?.length ?? 0;
  const roles = Array.isArray(facts?.experience) ? facts.experience.length : 0;
  const chars = (facts?.source_text ?? resumes.find((item) => item.extracted_text)?.extracted_text ?? "").length;
  return resumes.map((resume) => ({
    storage_path: resume.storage_path,
    filename: resume.filename,
    mime_type: resume.mime_type ?? "application/pdf",
    chars: resume.extracted_text?.length || chars,
    skills,
    roles,
  }));
}

export function screeningSeed(input: {
  phone?: string | null;
  location?: string | null;
  links?: Record<string, string> | null;
  notice?: string | null;
  title?: string | null;
  standingLinks?: Record<string, string> | null;
}): Screening {
  const base = emptyDraft().screening;
  const location = input.location ?? "";
  const parts = location.split(",").map((item) => item.trim()).filter(Boolean);
  return {
    ...base,
    phone: input.phone ?? "",
    city: parts[0] ?? "",
    state: parts[1] ?? "",
    postcode: parts.length > 2 ? parts[parts.length - 2] : "",
    country: parts.length > 1 ? parts[parts.length - 1] : "",
    current_title: input.title ?? "",
    notice_period: input.notice ?? "",
    linkedin_url: input.links?.linkedin || input.standingLinks?.linkedin || "",
  };
}

export function mergeScreening(draft: CopilotDraft, seed: Screening): CopilotDraft {
  const current = draft.screening;
  const empty = emptyDraft().screening;
  const next = { ...seed };
  (Object.keys(empty) as (keyof Screening)[]).forEach((key) => {
    const value = current[key];
    const untouched =
      value === empty[key] ||
      (Array.isArray(value) && value.length === 0) ||
      (typeof value === "object" && value && !Array.isArray(value) && Object.keys(value).length === 0);
    if (!untouched) {
      (next as Record<string, unknown>)[key] = value;
    }
  });
  return { ...draft, screening: next };
}

export function draftOrEmpty(row: Record<string, unknown> | null) {
  return row ? draftFromRow(row) : emptyDraft();
}
