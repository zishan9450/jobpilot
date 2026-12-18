import { describe, expect, it } from "vitest";
import { canApprove, canSubmit, dryRunHeadline, manualNextStep } from "./statuses";
import { factsSchema, preferencesSchema, splitList } from "./validation";

describe("approval gates", () => {
  it("approves only a valid prepared packet", () => {
    expect(canApprove({ status: "prepared", validation_ok: true })).toBe(true);
    expect(canApprove({ status: "prepared", validation_ok: false })).toBe(false);
    expect(canApprove({ status: "approved", validation_ok: true })).toBe(false);
  });

  it("allows live submit only after approval on a supported ATS", () => {
    expect(canSubmit({ status: "approved", validation_ok: true, ats: "greenhouse" })).toBe(true);
    expect(canSubmit({ status: "prepared", validation_ok: true, ats: "greenhouse" })).toBe(false);
    expect(canSubmit({ status: "approved", validation_ok: true, ats: "workday" })).toBe(false);
    expect(canSubmit({ status: "rejected", validation_ok: true, ats: "lever" })).toBe(false);
  });

  it("describes a dry run that did not submit", () => {
    expect(dryRunHeadline({ submitted: false, status: "dry_run" })).toMatch(/Nothing was submitted/);
    expect(dryRunHeadline(null)).toMatch(/No apply result/);
  });

  it("shows the real hold reason instead of the generic dry-run line", () => {
    expect(
      dryRunHeadline({
        submitted: false,
        status: "dry_run",
        blocked_reason: "dry-run stops before submit",
        hold_reason: "this company already has an application today",
      }),
    ).toBe("this company already has an application today");
  });

  it("explains a manual application and the next step", () => {
    expect(manualNextStep()).toMatch(/apply yourself/);
    expect(dryRunHeadline({ submitted: false, status: "manual" })).toMatch(/apply yourself/);
  });
});

describe("forms", () => {
  it("requires a role before facts can be locked", () => {
    const parsed = factsSchema.safeParse({
      full_name: "Avery Shah",
      email: "avery@example.com",
      skills: ["Python"],
      experience: [],
    });
    expect(parsed.success).toBe(false);
  });

  it("accepts a short preference list and splits comma text", () => {
    expect(splitList(" Data Engineer, , Bengaluru ")).toEqual(["Data Engineer", "Bengaluru"]);
    expect(splitList("Stripe (Connect, Checkout), Pune")).toEqual(["Stripe (Connect, Checkout)", "Pune"]);
    const parsed = preferencesSchema.safeParse({
      titles: ["Data Engineer"],
      remote: "any",
      salary_floor: null,
      daily_application_cap: 5,
      auto_apply: false,
      max_years_required: 4,
      min_score: 0.28,
      notify_email: true,
    });
    expect(parsed.success).toBe(true);
  });
});
