import { describe, expect, it } from "vitest";
import { safeNextPath } from "./redirect";

describe("safeNextPath", () => {
  it("keeps a relative path", () => {
    expect(safeNextPath("/dashboard")).toBe("/dashboard");
    expect(safeNextPath("/applications/abc?tab=review")).toBe("/applications/abc?tab=review");
    expect(safeNextPath(null)).toBe("/copilots");
    expect(safeNextPath("")).toBe("/copilots");
  });

  it("rejects absolute and protocol-relative targets", () => {
    expect(safeNextPath("https://evil.example/phish")).toBe("/copilots");
    expect(safeNextPath("//evil.example")).toBe("/copilots");
    expect(safeNextPath("///evil.example")).toBe("/copilots");
    expect(safeNextPath("/\\evil.example")).toBe("/copilots");
    expect(safeNextPath("/\\/evil.example")).toBe("/copilots");
    expect(safeNextPath("/%2f%2fevil.example")).toBe("/copilots");
    expect(safeNextPath("/%5cevil.example")).toBe("/copilots");
    expect(safeNextPath("http://127.0.0.1/dashboard")).toBe("/copilots");
    expect(safeNextPath("/dashboard\nSet-Cookie: x")).toBe("/copilots");
  });
});
