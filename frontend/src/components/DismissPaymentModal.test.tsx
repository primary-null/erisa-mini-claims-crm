import "@testing-library/jest-dom/vitest";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import type { UnmatchedPayment } from "../types/api";
import { DismissPaymentModal } from "./DismissPaymentModal";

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

const conflict: UnmatchedPayment = {
  id: "9",
  account_id: "H01",
  claim_number: "100",
  payment_date: "2026-11-01",
  amount_cents: 9800,
  reference: "PMT-777",
  reason: "",
  hold_flags: ["PAYMENT_REFERENCE_CONFLICT"],
};

function renderModal(respond: () => Response) {
  const bodies: Record<string, unknown>[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: string, options?: RequestInit) => {
      if (input === "/api/payments/9/dismiss") {
        bodies.push(JSON.parse(String(options?.body)));
        return respond();
      }
      throw new Error(`unexpected request ${input}`);
    }),
  );
  const onDismissed = vi.fn();
  render(
    <QueryClientProvider client={new QueryClient()}>
      <DismissPaymentModal payment={conflict} onClose={vi.fn()} onDismissed={onDismissed} />
    </QueryClientProvider>,
  );
  return { bodies, onDismissed };
}

describe("DismissPaymentModal", () => {
  it("requires a written reason and posts it", async () => {
    const user = userEvent.setup();
    const { bodies, onDismissed } = renderModal(() =>
      Response.json({ id: 9, dismissed_at: "2026-12-07T10:00:00", dismissal_reason: "dup" }),
    );

    expect(screen.getByText(/Reference already imported with different details/)).toBeInTheDocument();
    const submit = screen.getByRole("button", { name: "Dismiss payment" });
    expect(submit).toBeDisabled();
    await user.type(screen.getByRole("textbox", { name: /Reason/ }), "   ");
    expect(submit).toBeDisabled();

    await user.type(screen.getByRole("textbox", { name: /Reason/ }), "Same remit as PMT-777 #1");
    expect(submit).toBeEnabled();
    await user.click(submit);
    await vi.waitFor(() => expect(onDismissed).toHaveBeenCalled());
    expect(bodies[0]).toEqual({ reason: "Same remit as PMT-777 #1" });
  });

  it("shows the server's refusal", async () => {
    const user = userEvent.setup();
    const { onDismissed } = renderModal(() =>
      Response.json({ detail: "Payment is already matched." }, { status: 422 }),
    );
    await user.type(screen.getByRole("textbox", { name: /Reason/ }), "dup");
    await user.click(screen.getByRole("button", { name: "Dismiss payment" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Payment is already matched.");
    expect(onDismissed).not.toHaveBeenCalled();
  });
});
