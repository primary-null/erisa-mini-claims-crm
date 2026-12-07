import "@testing-library/jest-dom/vitest";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ImportPage } from "./ImportPage";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function item(overrides: Record<string, unknown>) {
  return {
    id: 1,
    account_id: "H02",
    raw_claim_number: "7837256",
    normalized_claim_number: "7837256",
    payment_date: "2026-11-15",
    amount_cents: 150000,
    reference_normalized: "PMT-1",
    data_quality_flags: [],
    ...overrides,
  };
}

describe("ImportPage quarantine", () => {
  it("shows why each payment is held", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: string) => {
        if (input === "/api/imports/batches") return Response.json([]);
        if (input === "/api/dashboard/recovery") {
          return Response.json({
            unmatched_quarantine: {
              count: 3,
              total_amount_cents: 315000,
              held_reversal_count: 1,
              held_reversal_cents: 125000,
              items: [
                item({ id: 1, reference_normalized: "PMT-ORPHAN" }),
                item({
                  id: 2,
                  reference_normalized: "PMT-NEG",
                  amount_cents: -125000,
                  data_quality_flags: ["NEGATIVE_PAYMENT"],
                }),
                item({
                  id: 3,
                  reference_normalized: "PMT-BOTH",
                  amount_cents: 40000,
                  data_quality_flags: ["INVALID_PAYMENT_DATE", "ZERO_PAYMENT"],
                }),
              ],
            },
          });
        }
        throw new Error(`unexpected request ${input}`);
      }),
    );

    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <MemoryRouter>
          <ImportPage />
        </MemoryRouter>
      </QueryClientProvider>,
    );

    const orphanRow = (await screen.findByText("PMT-ORPHAN")).closest("tr")!;
    expect(
      within(orphanRow).getByText(
        "No matching claim found for hospital + normalized claim number",
      ),
    ).toBeInTheDocument();

    const negRow = screen.getByText("PMT-NEG").closest("tr")!;
    expect(
      within(negRow).getByText("Negative amount (reversal or recoupment)"),
    ).toBeInTheDocument();
    expect(within(negRow).queryByText(/No matching claim/)).toBeNull();

    const bothRow = screen.getByText("PMT-BOTH").closest("tr")!;
    expect(
      within(bothRow).getByText(
        "Payment date unreadable (import date shown as placeholder)",
      ),
    ).toBeInTheDocument();
    expect(within(bothRow).getByText("$0.00 payment")).toBeInTheDocument();
  });
});
