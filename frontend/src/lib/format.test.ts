import { describe, it, expect } from "vitest";
import { humanizeFlagCode, formatUsd, formatAiUnavailableMessage } from "./format";

describe("humanizeFlagCode", () => {
  it("maps known data quality flag codes to human-readable labels", () => {
    expect(humanizeFlagCode("PAID_WITHOUT_PAYMENT").label).toBe(
      "Paid with $0 matched cash",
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
