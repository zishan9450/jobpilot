import { describe, expect, it } from "vitest";
import {
  applyModeFromAutoSubmit,
  autoSubmitFromCopilots,
  copilotsOutOfSync,
} from "./apply-mode";

describe("auto-submit and copilot apply mode", () => {
  it("maps the Settings toggle onto the worker apply mode", () => {
    expect(applyModeFromAutoSubmit(true)).toBe("full_auto");
    expect(applyModeFromAutoSubmit(false)).toBe("manual_review");
  });

  it("treats Auto-submit as on when any active copilot is full auto", () => {
    expect(
      autoSubmitFromCopilots([
        { status: "paused", apply_mode: "full_auto" },
        { status: "active", apply_mode: "manual_review" },
      ]),
    ).toBe(false);
    expect(
      autoSubmitFromCopilots([
        { status: "active", apply_mode: "manual_review" },
        { status: "active", apply_mode: "full_auto" },
      ]),
    ).toBe(true);
  });

  it("flags active copilots that would ignore the Settings toggle", () => {
    const stuck = copilotsOutOfSync(true, [
      { id: "a", name: "Data Engineer Copilot", status: "active", apply_mode: "manual_review" },
      { id: "b", name: "Paused", status: "paused", apply_mode: "manual_review" },
    ]);
    expect(stuck).toHaveLength(1);
    expect(stuck[0]?.id).toBe("a");
    expect(copilotsOutOfSync(false, [{ status: "active", apply_mode: "manual_review" }])).toEqual([]);
  });
});
