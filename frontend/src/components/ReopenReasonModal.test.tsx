import { useState } from "react";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import "@testing-library/jest-dom/vitest";
import { ReopenReasonModal } from "./ReopenReasonModal";

beforeAll(() => {
  HTMLDialogElement.prototype.showModal ??= function showModal(this: HTMLDialogElement) {
    this.setAttribute("open", "");
  };
  HTMLDialogElement.prototype.close ??= function close(this: HTMLDialogElement) {
    this.removeAttribute("open");
  };
});

afterEach(() => {
  cleanup();
});

function createDefaultProps(
  overrides: Partial<Parameters<typeof ReopenReasonModal>[0]> = {},
) {
  return {
    open: true,
    targetStatus: "Paid",
    isSubmitting: false,
    serverError: null,
    onCancel: vi.fn(),
    onConfirm: vi.fn(),
    ...overrides,
  };
}

describe("ReopenReasonModal", () => {
  it("focuses the reason and restores trigger focus when Escape cancels", async () => {
    const user = userEvent.setup();
    const props = createDefaultProps();

    function ReopenControl() {
      const [open, setOpen] = useState(false);
      return (
        <>
          <button onClick={() => setOpen(true)}>Change status</button>
          <ReopenReasonModal
            {...props}
            open={open}
            onCancel={() => {
              props.onCancel();
              setOpen(false);
            }}
          />
        </>
      );
    }

    render(<ReopenControl />);
    const trigger = screen.getByRole("button", { name: "Change status" });
    await user.click(trigger);
    expect(screen.getByLabelText(/Reopen reason/i)).toHaveFocus();

    await user.keyboard("{Escape}");
    expect(props.onCancel).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(trigger).toHaveFocus();
  });

  it("submits trimmed reason when requireZeroCashAck is false", async () => {
    const user = userEvent.setup();
    const props = createDefaultProps({ requireZeroCashAck: false });
    const { container } = render(<ReopenReasonModal {...props} />);

    const textarea = container.querySelector<HTMLTextAreaElement>(
      "#reopen-reason-input",
    );
    expect(textarea).not.toBeNull();

    await user.type(textarea!, "  New payer EOB received  ");
    await user.click(screen.getByRole("button", { name: /Confirm Reopen/i }));

    expect(props.onConfirm).toHaveBeenCalledTimes(1);
    expect(props.onConfirm).toHaveBeenCalledWith("New payer EOB received");
  });

  it("shows validation error and does not call onConfirm on empty submit", () => {
    const props = createDefaultProps({ requireZeroCashAck: false });
    const { container } = render(<ReopenReasonModal {...props} />);

    const textarea = container.querySelector<HTMLTextAreaElement>(
      "#reopen-reason-input",
    );
    expect(textarea).not.toBeNull();
    const form = textarea!.closest("form");
    expect(form).not.toBeNull();

    fireEvent.submit(form!);

    expect(props.onConfirm).not.toHaveBeenCalled();
    expect(
      screen.getByText(
        "A reopen reason is required when leaving Denied - Final.",
      ),
    ).toBeInTheDocument();
  });

  it("requires zero-cash acknowledgement when requireZeroCashAck is true", async () => {
    const user = userEvent.setup();
    const props = createDefaultProps({ requireZeroCashAck: true });
    const { container } = render(<ReopenReasonModal {...props} />);

    const textarea = container.querySelector<HTMLTextAreaElement>(
      "#reopen-reason-input",
    );
    expect(textarea).not.toBeNull();

    await user.type(textarea!, "Confirmed paid adjustment");
    await user.click(screen.getByRole("button", { name: /Confirm Reopen/i }));

    expect(props.onConfirm).not.toHaveBeenCalled();
    expect(
      screen.getByText(
        /Acknowledge that verified matched payments total \$0\.00 or less/,
      ),
    ).toBeInTheDocument();

    const checkbox = screen.getByLabelText(
      /Verified matched payments on this claim total/i,
    );
    await user.click(checkbox);
    await user.click(screen.getByRole("button", { name: /Confirm Reopen/i }));

    expect(props.onConfirm).toHaveBeenCalledTimes(1);
    expect(props.onConfirm).toHaveBeenCalledWith("Confirmed paid adjustment");
  });
});
