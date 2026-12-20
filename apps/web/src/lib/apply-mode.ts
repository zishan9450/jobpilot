import type { ApplyMode } from "@/lib/copilots";

export type CopilotModeRow = {
  id?: string;
  name?: string;
  status: string;
  apply_mode: string;
};

export function applyModeFromAutoSubmit(autoSubmit: boolean): ApplyMode {
  return autoSubmit ? "full_auto" : "manual_review";
}

export function autoSubmitFromCopilots(copilots: CopilotModeRow[]): boolean {
  return copilots.some((copilot) => copilot.status === "active" && copilot.apply_mode === "full_auto");
}

export function copilotsOutOfSync(autoSubmit: boolean, copilots: CopilotModeRow[]): CopilotModeRow[] {
  const expected = applyModeFromAutoSubmit(autoSubmit);
  return copilots.filter((copilot) => copilot.status === "active" && copilot.apply_mode !== expected);
}

export function modeLabelFor(mode: string): string {
  return mode === "full_auto" ? "Full Auto-Apply" : "Auto-Save & Manual Review";
}
