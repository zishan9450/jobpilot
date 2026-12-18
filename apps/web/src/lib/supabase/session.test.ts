import { describe, expect, it } from "vitest";
import { isSpeculativePrefetch } from "./session";

describe("isSpeculativePrefetch", () => {
  it("treats static, runtime, and shell prefetches as speculative", () => {
    for (const routerPrefetch of ["1", "2", "3"]) {
      expect(isSpeculativePrefetch({ routerPrefetch, purpose: null, secPurpose: null, middlewarePrefetch: null })).toBe(true);
    }
  });

  it("keeps a real navigation on the session-refresh path", () => {
    expect(isSpeculativePrefetch({ routerPrefetch: "4", purpose: null, secPurpose: null, middlewarePrefetch: null })).toBe(false);
    expect(isSpeculativePrefetch({ routerPrefetch: null, purpose: null, secPurpose: null, middlewarePrefetch: null })).toBe(false);
  });

  it("recognizes browser prefetch headers", () => {
    expect(isSpeculativePrefetch({ routerPrefetch: null, purpose: "prefetch", secPurpose: null, middlewarePrefetch: null })).toBe(true);
    expect(isSpeculativePrefetch({ routerPrefetch: null, purpose: null, secPurpose: "prefetch", middlewarePrefetch: null })).toBe(true);
    expect(isSpeculativePrefetch({ routerPrefetch: null, purpose: null, secPurpose: null, middlewarePrefetch: "1" })).toBe(true);
  });
});
