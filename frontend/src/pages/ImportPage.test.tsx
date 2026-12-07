import "@testing-library/jest-dom/vitest";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { ImportPage } from "./ImportPage";

const { useAuth } = vi.hoisted(() => ({
  useAuth: vi.fn(() => ({ user: { role: "analyst" } })),
}));
vi.mock("../context/AuthContext", () => ({ useAuth }));

beforeAll(() => {
  // jsdom has no modal dialog support.
  HTMLDialogElement.prototype.showModal ??= function showModal(this: HTMLDialogElement) {
    this.setAttribute("open", "");
  };
  HTMLDialogElement.prototype.close ??= function close(this: HTMLDialogElement) {
    this.removeAttribute("open");
  };
});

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

it.each(["analyst", "admin"])("shows directory import only to admins (%s)", (role) => {
  useAuth.mockReturnValueOnce({ user: { role } });
  vi.stubGlobal("fetch", vi.fn(async () => Response.json([])));
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter>
        <ImportPage />
      </MemoryRouter>
    </QueryClientProvider>,
  );

  const button = screen.queryByRole("button", { name: "Import Sample Data" });
  expect(Boolean(button)).toBe(role === "admin");
});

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

  it("dismisses a held payment as a duplicate with a reason", async () => {
    let dismissed = false;
    const dismissBodies: unknown[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: string, options?: RequestInit) => {
        if (input === "/api/imports/batches") return Response.json([]);
        if (input === "/api/dashboard/recovery") {
          const items = dismissed
            ? []
            : [
                item({
                  id: 5,
                  reference_normalized: "PMT-DUP",
                  data_quality_flags: ["PAYMENT_REFERENCE_CONFLICT"],
                }),
              ];
          return Response.json({
            unmatched_quarantine: {
              count: items.length,
              total_amount_cents: dismissed ? 0 : 150000,
              held_reversal_count: 0,
              held_reversal_cents: 0,
              items,
            },
          });
        }
        if (input === "/api/payments/5/dismiss") {
          dismissed = true;
          dismissBodies.push(JSON.parse(String(options?.body)));
          return Response.json({ id: 5, dismissed_at: "2026-12-07T10:00:00" });
        }
        throw new Error(`unexpected request ${input}`);
      }),
    );
    const user = userEvent.setup();
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <MemoryRouter>
          <ImportPage />
        </MemoryRouter>
      </QueryClientProvider>,
    );

    const row = (await screen.findByText("PMT-DUP")).closest("tr")!;
    expect(within(row).getByRole("button", { name: "Attach payment PMT-DUP" })).toBeInTheDocument();
    await user.click(
      within(row).getByRole("button", { name: "Dismiss payment PMT-DUP as duplicate" }),
    );
    await user.type(
      screen.getByRole("textbox", { name: /Reason/ }),
      "Repeats the first PMT-DUP remit",
    );
    await user.click(screen.getByRole("button", { name: "Dismiss payment" }));

    await vi.waitFor(() => expect(screen.queryByText("PMT-DUP")).toBeNull());
    expect(dismissBodies).toEqual([{ reason: "Repeats the first PMT-DUP remit" }]);
    expect(
      await screen.findByText("No quarantined unmatched payments right now."),
    ).toBeInTheDocument();
  });
});
