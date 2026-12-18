import { describe, expect, it } from "vitest";
import {
  copilotName,
  emptyDraft,
  emptyScreening,
  fillEmptyScreening,
  jobMatchesCopilot,
  passesMatchLevel,
  previewMatches,
  resumeQuality,
  similarTitles,
  standingPayload,
  type PreviewJob,
} from "./copilots";

function job(patch: Partial<PreviewJob> = {}): PreviewJob {
  return {
    id: "greenhouse:acme:1",
    title: "Data Engineer",
    company: "Northwind",
    location: "Pune, India",
    is_remote: false,
    description: "Build Python and SQL pipelines. English.",
    department: "Data",
    discovered_at: new Date().toISOString(),
    url: "https://example.com/jobs/1",
    ...patch,
  };
}

function draft(patch: Partial<ReturnType<typeof emptyDraft>> = {}) {
  return {
    ...emptyDraft(),
    job_titles: ["Data Engineer"],
    onsite_locations: ["Anywhere in India"],
    time_zones: ["South Asia"],
    include_keywords: ["Python"],
    industries: ["Data"],
    languages: ["English"],
    ...patch,
  };
}

describe("copilot wizard helpers", () => {
  it("suggests similar titles that are not already selected", () => {
    expect(similarTitles(["Data Engineer", "Analytics Engineer"])).not.toContain("Analytics Engineer");
    expect(similarTitles(["Data Engineer"])).toContain("ETL Engineer");
  });

  it("filters titles, workplace, job type, seniority, zones, keywords, and companies", () => {
    const base = draft({ seniority_levels: ["Mid-to-Senior Level"], exclude_keywords: ["night shift"], exclude_companies: ["Blocked Co"] });
    expect(jobMatchesCopilot(base, job()).ok).toBe(true);
    expect(jobMatchesCopilot(base, job({ title: "Senior Director of Sales" })).ok).toBe(false);
    expect(jobMatchesCopilot(base, job({ title: "Data Engineer Intern" })).ok).toBe(false);
    expect(jobMatchesCopilot(draft({ job_types: ["internship"] }), job({ title: "Data Engineer Intern" })).ok).toBe(true);
    expect(jobMatchesCopilot(base, job({ location: "Austin, TX", is_remote: false })).ok).toBe(false);
    expect(jobMatchesCopilot(base, job({ location: "Remote", is_remote: true })).ok).toBe(true);
    expect(jobMatchesCopilot(base, job({ description: "Python pipelines. English. night shift required." })).ok).toBe(false);
    expect(jobMatchesCopilot(base, job({ company: "Blocked Co" })).ok).toBe(false);
    expect(
      jobMatchesCopilot(draft({ time_zones: ["Middle East"], include_flexible_timezone: false }), job()).ok,
    ).toBe(false);
    expect(jobMatchesCopilot(draft({ include_keywords: ["Spark"] }), job()).reasons).toContain("include keywords");
  });

  it("maps match levels the way the worker does", () => {
    expect(passesMatchLevel("high", true, "partial", 0.55)).toBe(true);
    expect(passesMatchLevel("high", true, "partial", 0.54)).toBe(false);
    expect(passesMatchLevel("higher", true, "partial", 0.65)).toBe(true);
    expect(passesMatchLevel("higher", true, "partial", 0.64)).toBe(false);
    expect(passesMatchLevel("highest", true, "strong", 0.75)).toBe(true);
    expect(passesMatchLevel("highest", true, "partial", 0.9)).toBe(false);
    expect(passesMatchLevel("high", false, "weak", 0.2)).toBe(true);
  });

  it("previews the last 24 hours and the overflow count", () => {
    const older = job({ id: "old", discovered_at: new Date(Date.now() - 3 * 24 * 60 * 60 * 1000).toISOString() });
    const recent = Array.from({ length: 8 }, (_, index) => job({ id: `new-${index}`, title: "Data Engineer" }));
    const preview = previewMatches([older, ...recent], draft());
    expect(preview.last24h).toBe(8);
    expect(preview.cards).toHaveLength(6);
    expect(preview.more).toBe(2);
    expect(preview.total).toBe(9);
  });

  it("derives resume badges and a default copilot name", () => {
    expect(resumeQuality({ chars: 1200, skills: 8, roles: 2, mime: "application/pdf" })).toEqual({
      length: "Good",
      content: "Good",
      ats: "Good",
    });
    expect(resumeQuality({ chars: 40, skills: 0, roles: 0, mime: "text/plain" }).ats).toBe("Check");
    expect(copilotName(draft({ name: "", job_titles: ["Data Engineer"] }))).toBe("Data Engineer Copilot");
  });

  it("fills empty screening answers and keeps existing standing fields", () => {
    const filled = fillEmptyScreening(emptyScreening(), {
      current_ctc: "500000",
      expected_ctc: "1000000",
      sponsorship: "yes",
      india_authorized: "yes",
      current_title: "Software Engineer",
      links: { github: "https://github.com/ada", linkedin: "https://linkedin.com/in/ada" },
    });
    expect(filled.current_salary).toBe("500000");
    expect(filled.requires_sponsorship).toBe(true);
    expect(filled.authorized_countries).toEqual(["India"]);
    expect(filled.linkedin_url).toContain("linkedin.com");

    const saved = standingPayload(
      { ...filled, current_salary: "", requires_sponsorship: false },
      { current_company: "Acme", pronouns: "they/them", current_ctc: "500000", links: { github: "https://github.com/ada" } },
      true,
    );
    expect(saved.current_company).toBe("Acme");
    expect(saved.pronouns).toBe("they/them");
    expect(saved.current_ctc).toBe("500000");
    expect(saved.sponsorship).toBe("no");
    expect(saved.links?.github).toContain("github.com");
  });
});
