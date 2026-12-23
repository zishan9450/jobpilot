export type QuickFinishHold =
  | "captcha"
  | "unanswered_field"
  | "low_confidence"
  | "unconfirmed"
  | "ready"
  | string;

export type QuickFinishItem = {
  id: string;
  company: string;
  title: string;
  url: string;
  apply_url: string;
  ats: string;
  source_type: string;
  status: string;
  hold_reason: QuickFinishHold;
  hold_detail: string;
  updated_at?: string;
};

export type QuickFinishQueue = {
  items: QuickFinishItem[];
  counts: {
    total: number;
    captcha: number;
    ready: number;
    unconfirmed: number;
  };
};

export function applicationUrl(ats: string | null | undefined, url: string | null | undefined): string {
  const raw = (url ?? "").trim();
  if (!raw) return "";
  const trimmed = raw.replace(/\/+$/, "");
  const kind = (ats ?? "").toLowerCase();
  if (kind === "ashby" && !trimmed.endsWith("/application")) return `${trimmed}/application`;
  if (kind === "lever" && !trimmed.endsWith("/apply")) return `${trimmed}/apply`;
  return raw;
}

export function holdReason(status: string, hold: string, challenge = ""): QuickFinishHold {
  const folded = `${hold} ${challenge}`.toLowerCase();
  if (status === "submit_unconfirmed") return "unconfirmed";
  if (folded.includes("captcha")) return "captcha";
  if (hold.toLowerCase().includes("unanswered")) return "unanswered_field";
  if (hold.toLowerCase().includes("confidence")) return "low_confidence";
  if (status === "prepared") return "ready";
  if (status === "needs_you") return hold || "needs_you";
  return hold || status || "ready";
}

export function autofillHref(applyUrl: string, applicationId: string): string {
  const base = applyUrl.split("#")[0] ?? applyUrl;
  return `${base}#jobpilot_app=${applicationId}`;
}

export function atsLabel(ats: string): string {
  const kind = ats.toLowerCase();
  if (kind === "ashby") return "Ashby";
  if (kind === "greenhouse") return "Greenhouse";
  if (kind === "lever") return "Lever";
  return ats || "ATS";
}

export function holdLabel(reason: string): string {
  if (reason === "captcha") return "CAPTCHA";
  if (reason === "unanswered_field") return "Unanswered field";
  if (reason === "low_confidence") return "Low confidence";
  if (reason === "unconfirmed") return "Unconfirmed";
  if (reason === "ready") return "Ready";
  return reason.replaceAll("_", " ");
}
