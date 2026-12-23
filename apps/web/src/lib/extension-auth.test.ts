import { describe, expect, it } from "vitest";
import { hashExtensionToken, mintExtensionToken } from "./extension-auth";
import { applicationUrl, autofillHref, holdReason } from "./quick-finish";
import { markdownToPdf, safePdfFilename } from "./resume-pdf";

describe("extension tokens", () => {
  it("stores only a SHA-256 hash of the minted token", () => {
    const minted = mintExtensionToken();
    expect(minted.token.startsWith("jp_ext_")).toBe(true);
    expect(minted.hash).toBe(hashExtensionToken(minted.token));
    expect(minted.hash).toMatch(/^[0-9a-f]{64}$/);
    expect(minted.hash).not.toContain(minted.token);
  });
});

describe("quick finish helpers", () => {
  it("opens Ashby and Lever on the application form", () => {
    expect(applicationUrl("ashby", "https://jobs.ashbyhq.com/notion/abc")).toBe(
      "https://jobs.ashbyhq.com/notion/abc/application",
    );
    expect(applicationUrl("lever", "https://jobs.lever.co/wealthfront/xyz")).toBe(
      "https://jobs.lever.co/wealthfront/xyz/apply",
    );
    expect(applicationUrl("greenhouse", "https://boards.greenhouse.io/databricks/jobs/1")).toBe(
      "https://boards.greenhouse.io/databricks/jobs/1",
    );
  });

  it("classifies captcha holds ahead of a generic needs_you reason", () => {
    expect(holdReason("needs_you", "captcha detected")).toBe("captcha");
    expect(holdReason("needs_you", "unanswered required field")).toBe("unanswered_field");
    expect(holdReason("needs_you", "an LLM answer is below the confidence gate")).toBe("low_confidence");
    expect(holdReason("submit_unconfirmed", "submit was clicked")).toBe("unconfirmed");
    expect(holdReason("prepared", "")).toBe("ready");
  });

  it("adds the application hash the extension looks for", () => {
    expect(autofillHref("https://jobs.lever.co/acme/1/apply", "app-1")).toBe(
      "https://jobs.lever.co/acme/1/apply#jobpilot_app=app-1",
    );
  });
});

describe("tailored resume pdf", () => {
  it("writes a PDF header the file input can attach", () => {
    const bytes = markdownToPdf("# Avery Shah\nData engineer");
    const header = new TextDecoder().decode(bytes.slice(0, 5));
    expect(header).toBe("%PDF-");
    expect(safePdfFilename("Avery Shah resume")).toBe("Avery_Shah_resume.pdf");
  });
});
