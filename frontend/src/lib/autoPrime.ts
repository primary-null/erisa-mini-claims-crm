import type { LocalRuntime } from "../types/api";

/** Desk settle after sign-in before a silent local-LLM prime. */
export const AUTO_PRIME_AFTER_MS = 8_000;

export function needsAutoPrime(
  runtime: Pick<
    LocalRuntime,
    "llm_configured" | "ollama_detected" | "warmup_recommended"
  > | null | undefined,
): boolean {
  return Boolean(runtime?.llm_configured && runtime.ollama_detected && runtime.warmup_recommended);
}
