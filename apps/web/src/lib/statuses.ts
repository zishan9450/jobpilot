export const TRACKER_STATUSES = [
  "prepared",
  "approved",
  "needs_you",
  "submitted",
  "submit_unconfirmed",
  "interviewing",
  "offer",
  "rejected",
  "manual",
  "withdrawn",
] as const;

export type TrackerStatus = (typeof TRACKER_STATUSES)[number];

export const STATUS_LABEL: Record<string, string> = {
  matched: "Matched",
  prepared: "Prepared",
  approved: "Approved",
  submitted: "Submitted",
  submit_unconfirmed: "Submit unconfirmed",
  interviewing: "Interviewing",
  offer: "Offer",
  rejected: "Rejected",
  needs_you: "Needs you",
  manual: "Apply yourself",
  withdrawn: "Withdrawn",
};

/** Statuses a person can set themselves. Submission is reserved for the worker. */
export const USER_MOVES = [
  "prepared",
  "approved",
  "needs_you",
  "interviewing",
  "offer",
  "rejected",
  "manual",
  "withdrawn",
] as const;

export function manualNextStep() {
  return (
    "Manual means Jobpilot will not submit this one. The site is not Greenhouse, Lever, or Ashby, " +
    "or it asked for a login or a captcha. Open the posting and apply yourself."
  );
}

export function canApprove(application: { status: string; validation_ok: boolean | null }) {
  return application.status === "prepared" && application.validation_ok === true;
}

export function canSubmit(application: {
  status: string;
  validation_ok: boolean | null;
  ats: string | null;
}) {
  const supported = application.ats === "greenhouse" || application.ats === "lever" || application.ats === "ashby";
  return application.validation_ok === true && supported && application.status === "approved";
}

const GENERIC_DRY_RUN = "dry-run stops before submit";

export function dryRunHeadline(
  result: { submitted?: boolean; status?: string; blocked_reason?: string | null; hold_reason?: string | null } | null,
) {
  if (!result) return "No apply result yet.";
  if (result.submitted) return "Submitted to the employer.";
  const hold = (result.hold_reason || "").trim();
  const blocked = (result.blocked_reason || "").trim();
  const specific = blocked && blocked !== GENERIC_DRY_RUN ? blocked : "";
  if (result.status === "submit_unconfirmed") {
    return hold || specific || "Submit was clicked, but the confirmation page was not recognised. It will not be retried.";
  }
  if (hold) return hold;
  if (result.status === "needs_answers" || result.status === "needs_human") {
    return specific || "The worker stopped and left this for you.";
  }
  if (result.status === "manual") return specific || manualNextStep();
  if (specific) return specific;
  return "Dry run finished. Nothing was submitted.";
}
