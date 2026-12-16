import { describe, expect, it } from "vitest";
import { safeNextPath } from "./redirect";

describe("safeNextPath", () => {
  it("keeps a relative path", () => {
    expect(safeNextPath("/dashboard")).toBe("/dashboard");
    expect(safeNextPath("/applications/abc?tab=review")).toBe("/applications/abc?tab=review");
    expect(safeNextPath(null)).toBe("/dashboard");
    expect(safeNextPath("")).toBe("/dashboard");
  });

  it("rejects absolute and protocol-relative targets", () => {
    expect(safeNextPath("https://evil.example/phish")).toBe("/dashboard");
    expect(safeNextPath("//evil.example")).toBe("/dashboard");
    expect(safeNextPath("///evil.example")).toBe("/dashboard");
    expect(safeNextPath("/\\evil.example")).toBe("/dashboard");
    expect(safeNextPath("/\\/evil.example")).toBe("/dashboard");
    expect(safeNextPath("/%2f%2fevil.example")).toBe("/dashboard");
    expect(safeNextPath("/%5cevil.example")).toBe("/dashboard");
    expect(safeNextPath("http://127.0.0.1/dashboard")).toBe("/dashboard");
    expect(safeNextPath("/dashboard\nSet-Cookie: x")).toBe("/dashboard");
  });
});
