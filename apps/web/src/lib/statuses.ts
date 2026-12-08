export const TRACKER_STATUSES = [
  "prepared",
  "approved",
  "needs_you",
  "submitted",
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
  interviewing: "Interviewing",
  offer: "Offer",
  rejected: "Rejected",
  needs_you: "Needs you",
  manual: "Manual",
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

export function canApprove(application: { status: string; validation_ok: boolean | null }) {
  return application.status === "prepared" && application.validation_ok === true;
}

export function canSubmit(application: {
  status: string;
  validation_ok: boolean | null;
  ats: string | null;
}) {
  const supported = application.ats === "greenhouse" || application.ats === "lever" || application.ats === "ashby";
  return application.validation_ok === true && supported && ["approved", "needs_you", "prepared"].includes(application.status);
}

export function dryRunHeadline(result: { submitted?: boolean; status?: string; blocked_reason?: string | null } | null) {
  if (!result) return "No apply result yet.";
  if (result.submitted) return "Submitted to the employer.";
  if (result.status === "needs_answers" || result.status === "needs_human") {
    return result.blocked_reason || "The worker stopped and left this for you.";
  }
  if (result.status === "manual") return result.blocked_reason || "This ATS stays manual.";
  return "Dry run finished. Nothing was submitted.";
}
