import "@testing-library/jest-dom/vitest";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import type { UnmatchedPayment } from "../types/api";
import { AttachPaymentModal } from "./AttachPaymentModal";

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

const claim = {
  id: 42,
  account_id: "H01",
  hospital_name: "Hospital H01",
  claim_number: "7837256",
  status: "In Review",
  remaining_owed_cents: 200000,
};

function payment(flags: string[], amount = 150000): UnmatchedPayment {
  return {
    id: "7",
    account_id: "H02",
    claim_number: "7837256",
    payment_date: "2026-12-07",
    amount_cents: amount,
    reference: "PMT-HELD",
    reason: "",
    hold_flags: flags,
  };
}

function stubServer() {
  const attachBodies: Record<string, unknown>[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: string, options?: RequestInit) => {
      if (input.startsWith("/api/claims")) {
        return Response.json({ items: [claim], total: 1 });
      }
      if (input === "/api/payments/7/attach") {
        attachBodies.push(JSON.parse(String(options?.body)));
        return Response.json({ id: 7, claim_id: 42, is_unmatched: false });
      }
      throw new Error(`unexpected request ${input}`);
    }),
  );
  return attachBodies;
}

function renderModal(p: UnmatchedPayment) {
  const onAttached = vi.fn();
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <AttachPaymentModal payment={p} onClose={vi.fn()} onAttached={onAttached} />
    </QueryClientProvider>,
  );
  return onAttached;
}

async function pickClaimAndReason(user: ReturnType<typeof userEvent.setup>) {
  await user.click(await screen.findByRole("radio", {}, { timeout: 2000 }));
  await user.type(screen.getByRole("textbox", { name: /Reason/ }), "Reviewed EOB");
}

describe("AttachPaymentModal held payments", () => {
  it("shows the hold reason and requires confirmation for a reversal", async () => {
    const bodies = stubServer();
    const user = userEvent.setup();
    const onAttached = renderModal(payment(["NEGATIVE_PAYMENT"], -125000));

    expect(screen.getByRole("note", { name: "Why this payment is held" })).toHaveTextContent(
      "Negative amount (reversal or recoupment)",
    );
    await pickClaimAndReason(user);
    const submit = screen.getByRole("button", { name: "Attach payment" });
    expect(submit).toBeDisabled();

    await user.click(screen.getByRole("checkbox"));
    expect(submit).toBeEnabled();
    await user.click(submit);
    await vi.waitFor(() => expect(onAttached).toHaveBeenCalledWith(42));
    expect(bodies[0]).toEqual({ claim_id: 42, reason: "Reviewed EOB", confirm_held: true });
  });

  it("requires the real payment date for an unreadable date", async () => {
    const bodies = stubServer();
    const user = userEvent.setup();
    const onAttached = renderModal(payment(["INVALID_PAYMENT_DATE"]));

    await pickClaimAndReason(user);
    const submit = screen.getByRole("button", { name: "Attach payment" });
    expect(submit).toBeDisabled();
    expect(screen.queryByRole("checkbox")).toBeNull();

    fireEvent.change(screen.getByLabelText(/Real payment date/), {
      target: { value: "2026-11-20" },
    });
    expect(submit).toBeEnabled();
    await user.click(submit);
    await vi.waitFor(() => expect(onAttached).toHaveBeenCalled());
    expect(bodies[0]).toEqual({
      claim_id: 42,
      reason: "Reviewed EOB",
      payment_date: "2026-11-20",
    });
  });

  it("refuses a reference conflict", async () => {
    stubServer();
    const user = userEvent.setup();
    renderModal(payment(["PAYMENT_REFERENCE_CONFLICT"]));

    expect(screen.getByRole("note", { name: "Why this payment is held" })).toHaveTextContent(
      /dismiss it as a\s+duplicate/,
    );
    await pickClaimAndReason(user);
    expect(screen.getByRole("button", { name: "Attach payment" })).toBeDisabled();
  });

  it("attaches an unflagged payment without extra fields", async () => {
    const bodies = stubServer();
    const user = userEvent.setup();
    const onAttached = renderModal(payment([]));

    expect(screen.queryByRole("note")).toBeNull();
    await pickClaimAndReason(user);
    await user.click(screen.getByRole("button", { name: "Attach payment" }));
    await vi.waitFor(() => expect(onAttached).toHaveBeenCalled());
    expect(bodies[0]).toEqual({ claim_id: 42, reason: "Reviewed EOB" });
  });
});
