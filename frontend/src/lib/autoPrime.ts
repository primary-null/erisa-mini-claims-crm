import type { LocalRuntime } from "../types/api";

/** Desk settle after sign-in before a silent local-LLM prime. */
export const AUTO_PRIME_AFTER_MS = 8_000;

export function needsAutoPrime(
  runtime: Pick<
    LocalRuntime,
    "llm_configured" | "llm_reachable" | "warmup_recommended"
  > | null | undefined,
): boolean {
  if (!runtime?.llm_configured) {
    return false;
  }
  return !runtime.llm_reachable || runtime.warmup_recommended;
}
