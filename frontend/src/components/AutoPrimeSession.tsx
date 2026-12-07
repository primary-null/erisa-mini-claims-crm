import { useEffect } from "react";
import { api } from "../lib/api";
import { AUTO_PRIME_AFTER_MS, needsAutoPrime } from "../lib/autoPrime";

type AutoPrimeSessionProps = {
  sessionKey: string | number | null | undefined;
  delayMs?: number;
};

export function AutoPrimeSession({
  sessionKey,
  delayMs = AUTO_PRIME_AFTER_MS,
}: AutoPrimeSessionProps) {
  useEffect(() => {
    if (sessionKey == null || sessionKey === "") {
      return;
    }

    let cancelled = false;
    const timer = window.setTimeout(() => {
      void (async () => {
        try {
          const runtime = await api.getLocalRuntime();
          if (cancelled || !needsAutoPrime(runtime)) {
            return;
          }
          await api.warmupLocalRuntime();
        } catch {
          // Desk users are not operators. Fail silent; Generate still fail-closed.
        }
      })();
    }, delayMs);

    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [sessionKey, delayMs]);

  return null;
}
