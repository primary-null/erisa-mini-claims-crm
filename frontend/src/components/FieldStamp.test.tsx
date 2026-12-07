import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import "@testing-library/jest-dom/vitest";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { humanizeFlagCode } from "../lib/format";
import { DeadlineBadge } from "./DeadlineBadge";
import { FieldStamp, PinButton, partitionFlags } from "./FieldStamp";
import { StatusBadge } from "./StatusBadge";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

const flag = (code: string) => humanizeFlagCode(code);

describe("StatusBadge", () => {
  it.each(["New", "In Review", "Appealed", "Paid", "Denied - Final"])(
    "keeps the word %s as an unfilled desk mark",
    (status) => {
      render(<StatusBadge status={status} />);
      const mark = screen.getByText(status);
      expect(mark).toHaveAttribute("data-status", status);
      expect(mark.className).not.toMatch(/-soft|ring-|rounded/);
    },
  );

  it("draws New as a corner-bracket kicker, not a hold pill", () => {
    render(<StatusBadge status="New" />);
    expect(screen.getByText("New").className).toMatch(/bracket-tl/);
    expect(screen.getByText("New").className).not.toMatch(/hold/);
  });
});

describe("partitionFlags", () => {
  it("maps each flag onto the field it describes", () => {
    const marks = partitionFlags(
      [
        "impossible_date_order",
        "denial_before_service",
        "missing_or_invalid_denial_received_date",
        "sentinel_denial_date",
        "missing_payer",
        "invalid_amount",
        "expected_exceeds_billed",
        "paid_without_payment",
        "paid_with_remaining_balance",
        "fully_paid_still_open",
        "duplicate_claim",
      ].map(flag),
    );
    expect(marks.dates.map((f) => f.code)).toEqual([
      "impossible_date_order",
      "denial_before_service",
    ]);
    expect(marks.deadline.map((f) => f.code)).toEqual([
      "missing_or_invalid_denial_received_date",
      "sentinel_denial_date",
    ]);
    expect(marks.payer.map((f) => f.code)).toEqual(["missing_payer"]);
    expect(marks.expected.map((f) => f.code)).toEqual([
      "invalid_amount",
      "expected_exceeds_billed",
    ]);
    expect(marks.paid.map((f) => f.code)).toEqual([
      "paid_without_payment",
      "paid_with_remaining_balance",
      "fully_paid_still_open",
    ]);
    expect(marks.other.map((f) => f.code)).toEqual(["duplicate_claim"]);
  });
});

describe("FieldStamp", () => {
  it("renders the value untouched when nothing is flagged", () => {
    const { container } = render(
      <FieldStamp flags={[]}>
        <span>DOS 03/01/2026</span>
      </FieldStamp>,
    );
    expect(container.querySelector(".field-bracket")).toBeNull();
    expect(screen.getByText("DOS 03/01/2026")).toBeInTheDocument();
  });

  it("brackets the date pair with a date-order stamp and full wording", () => {
    render(
      <FieldStamp flags={[flag("impossible_date_order")]}>
        <span>DOS 03/01/2026</span>
        <span>Denied 02/01/2026</span>
      </FieldStamp>,
    );
    expect(screen.getByText("date order")).toBeInTheDocument();
    const field = screen.getByText("DOS 03/01/2026").parentElement!;
    expect(field).toHaveClass("bracket", "field-bracket", "tone-critical");
    expect(field).toHaveAccessibleDescription(
      /Denial date before date of service/,
    );
  });
});

describe("DeadlineBadge Closed rule", () => {
  it("closes Paid only with matched cash and $0 remaining", () => {
    render(
      <DeadlineBadge
        appealDeadline="2027-01-01"
        daysUntil={40}
        status="Paid"
        needsDateCheck={false}
        paidAmountCents={1000}
        remainingOwedCents={0}
      />,
    );
    expect(screen.getByText("Closed")).toBeInTheDocument();
  });

  it.each([-12, 5])(
    "shows an Appealed claim as filed, never expired or urgent (%i days)",
    (daysUntil) => {
      render(
        <DeadlineBadge
          appealDeadline="2026-11-25"
          daysUntil={daysUntil}
          status="Appealed"
          needsDateCheck={false}
          remainingOwedCents={5000}
        />,
      );
      expect(screen.getByText("Appeal filed")).toBeInTheDocument();
      expect(screen.queryByText(/Expired|Critical|Urgent/)).toBeNull();
    },
  );

  it("still counts down for In Review", () => {
    render(
      <DeadlineBadge
        appealDeadline="2026-11-25"
        daysUntil={-12}
        status="In Review"
        needsDateCheck={false}
        remainingOwedCents={5000}
      />,
    );
    expect(screen.getByText("Expired 12d ago")).toBeInTheDocument();
  });

  it("does not close Paid with $0 matched cash", () => {
    render(
      <DeadlineBadge
        appealDeadline="2027-01-01"
        daysUntil={40}
        status="Paid"
        needsDateCheck={false}
        paidAmountCents={0}
        remainingOwedCents={5000}
      />,
    );
    expect(screen.queryByText("Closed")).toBeNull();
    expect(screen.getByText("40d left")).toBeInTheDocument();
  });

  it("explains denial-received flags on the date-check mark", () => {
    render(
      <DeadlineBadge
        appealDeadline={null}
        daysUntil={null}
        status="New"
        needsDateCheck
        flags={[flag("sentinel_denial_date")]}
      />,
    );
    expect(screen.getByText("Needs Date Check")).toHaveAccessibleDescription(
      /Placeholder date needs check/,
    );
  });
});

function withClient(ui: ReactNode) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return <QueryClientProvider client={client}>{ui}</QueryClientProvider>;
}

describe("PinButton", () => {
  it("pins without triggering the row click", async () => {
    const fetchMock = vi.fn(() =>
      Promise.resolve(Response.json({ pinned: true, claim_id: 7 })),
    );
    vi.stubGlobal("fetch", fetchMock);
    const onRow = vi.fn();
    const user = userEvent.setup();
    const { rerender } = render(
      withClient(
        <div onClick={onRow}>
          <PinButton claimId="7" pinned={false} />
        </div>,
      ),
    );

    await user.click(screen.getByRole("button", { name: "Pin claim" }));
    await waitFor(() =>
      expect(fetchMock).toHaveBeenCalledWith(
        "/api/claims/7/pin",
        expect.objectContaining({ method: "POST", credentials: "include" }),
      ),
    );
    expect(onRow).not.toHaveBeenCalled();

    rerender(
      withClient(
        <div onClick={onRow}>
          <PinButton claimId="7" pinned />
        </div>,
      ),
    );
    expect(screen.getByRole("button", { name: "Unpin claim" })).toHaveAttribute(
      "data-pinned",
      "true",
    );
  });

  it("unpins with DELETE and reports a server miss", async () => {
    const fetchMock = vi.fn(() =>
      Promise.resolve(Response.json({ detail: "Not Found" }, { status: 404 })),
    );
    vi.stubGlobal("fetch", fetchMock);
    const user = userEvent.setup();
    render(withClient(<PinButton claimId="9" pinned />));

    await user.click(screen.getByRole("button", { name: "Unpin claim" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Pin not saved");
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/claims/9/pin",
      expect.objectContaining({ method: "DELETE" }),
    );
    expect(screen.getByRole("button", { name: "Unpin claim" })).toBeEnabled();
  });
});
