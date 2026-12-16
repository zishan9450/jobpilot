import { describe, expect, it } from "vitest";
import { scopeIdempotencyKey } from "./idempotency";

const USER = "11111111-1111-4111-8111-111111111111";
const OTHER = "22222222-2222-4222-8222-222222222222";

describe("scopeIdempotencyKey", () => {
  it("prefixes the caller so a shared job id is not a shared queue key", () => {
    expect(scopeIdempotencyKey(USER, "prepare:greenhouse:acme:1")).toBe(
      `${USER}:prepare:greenhouse:acme:1`,
    );
    expect(scopeIdempotencyKey(OTHER, "prepare:greenhouse:acme:1")).not.toBe(
      scopeIdempotencyKey(USER, "prepare:greenhouse:acme:1"),
    );
  });

  it("does not prefix twice", () => {
    const once = scopeIdempotencyKey(USER, "prepare:job");
    expect(scopeIdempotencyKey(USER, once)).toBe(once);
  });

  it("rejects a key the database would reject", () => {
    expect(() => scopeIdempotencyKey("not-a-user", "prepare:job")).toThrow(/Not signed in/);
    expect(() => scopeIdempotencyKey(USER, "prepare job")).toThrow(/invalid idempotency key/);
  });
});
