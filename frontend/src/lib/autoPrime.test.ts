import { describe, expect, it } from "vitest";
import { needsAutoPrime } from "./autoPrime";

const base = {
  llm_configured: true,
  llm_reachable: true,
  warmup_recommended: false,
};

describe("needsAutoPrime", () => {
  it("skips when the runtime is missing or unconfigured", () => {
    expect(needsAutoPrime(null)).toBe(false);
    expect(needsAutoPrime(undefined)).toBe(false);
    expect(needsAutoPrime({ ...base, llm_configured: false })).toBe(false);
  });

  it("primes when the model is cold or warmup is recommended", () => {
    expect(needsAutoPrime({ ...base, llm_reachable: false })).toBe(true);
    expect(needsAutoPrime({ ...base, warmup_recommended: true })).toBe(true);
  });

  it("skips when the model is already warm", () => {
    expect(needsAutoPrime(base)).toBe(false);
  });
});
