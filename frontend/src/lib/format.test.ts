import { describe, it, expect } from "vitest";
import {
  formatAiUnavailableMessage,
  formatUsd,
  heldPaymentReason,
  humanizeFlagCode,
  needsZeroCashAck,
  quarantineDetail,
  quarantineHint,
} from "./format";

describe("humanizeFlagCode", () => {
  it("maps known data quality flag codes to human-readable labels", () => {
    expect(humanizeFlagCode("PAID_WITHOUT_PAYMENT").label).toBe(
      "Paid with $0 or less matched cash",
    );
    expect(
      humanizeFlagCode("MISSING_OR_INVALID_DENIAL_RECEIVED_DATE").label,
    ).toBe("Missing or invalid denial received date");
    expect(humanizeFlagCode("IMPOSSIBLE_DATE_ORDER").label).toBe(
      "Denial date before date of service",
    );
    expect(humanizeFlagCode("INVALID_AMOUNT").label).toBe("Invalid amount");
  });
});

describe("formatAiUnavailableMessage", () => {
  const keepWorking =
    "You can keep working this claim and try the summary again later.";

  it("keeps the fallback when the server is unreachable", () => {
    expect(formatAiUnavailableMessage(0, "ignored", keepWorking)).toBe(
      keepWorking,
    );
  });

  it("prefixes a structured 503 with the keep-working line", () => {
    expect(
      formatAiUnavailableMessage(
        503,
        "Local LLM is unreachable.",
        keepWorking,
      ),
    ).toBe(`Local LLM is unreachable. ${keepWorking}`);
  });
});

describe("formatUsd", () => {
  it("formats cents as USD currency strings", () => {
    expect(formatUsd(0)).toBe("$0.00");
    expect(formatUsd(10478269)).toBe("$104,782.69");
  });
});

describe("held payment text", () => {
  it("uses the no-matching-claim reason only without hold flags", () => {
    expect(heldPaymentReason([])).toBe(
      "No matching claim found for hospital + normalized claim number",
    );
    expect(heldPaymentReason(["NEGATIVE_PAYMENT", "INVALID_PAYMENT_DATE"])).toBe(
      "Negative amount (reversal or recoupment); Payment date unreadable (import date shown as placeholder)",
    );
  });

  it("mentions held reversals in the quarantine KPI only when present", () => {
    const base = {
      unmatched_payments_count: 2,
      unmatched_payments_cents: 275000,
      held_reversal_count: 0,
      held_reversal_cents: 0,
    };
    expect(quarantineHint(base)).toBe("2 unmatched held");
    expect(quarantineDetail(base)).toBe("$2,750.00 held across 2 unmatched payments.");

    const withReversal = { ...base, held_reversal_count: 1, held_reversal_cents: 125000 };
    expect(quarantineHint(withReversal)).toBe("2 unmatched held · incl. 1 reversal");
    expect(quarantineDetail(withReversal)).toContain("Includes 1 reversal totaling $1,250.00");
    expect(quarantineDetail(withReversal)).not.toContain("$-");
  });
});

describe("needsZeroCashAck", () => {
  it("requires the Paid acknowledgment for $0.00 or negative net cash", () => {
    expect(needsZeroCashAck(0)).toBe(true);
    expect(needsZeroCashAck(-1)).toBe(true);
    expect(needsZeroCashAck(-125000)).toBe(true);
    expect(needsZeroCashAck(undefined)).toBe(true);
    expect(needsZeroCashAck(1)).toBe(false);
  });
});
