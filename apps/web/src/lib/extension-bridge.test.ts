import { describe, expect, it } from "vitest";
import { isAllowedBridgeOrigin } from "./extension-bridge";

describe("extension bridge origins", () => {
  it("allows only the JobPilot production origin and local Next.js", () => {
    expect(isAllowedBridgeOrigin("https://jobpilot-six-indol.vercel.app")).toBe(true);
    expect(isAllowedBridgeOrigin("http://localhost:3000")).toBe(true);
    expect(isAllowedBridgeOrigin("https://jobs.ashbyhq.com")).toBe(false);
    expect(isAllowedBridgeOrigin("https://evil.example")).toBe(false);
    expect(isAllowedBridgeOrigin("http://localhost:3001")).toBe(false);
  });
});
