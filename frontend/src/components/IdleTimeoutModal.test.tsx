import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import "@testing-library/jest-dom/vitest";
import { afterEach, describe, expect, it, vi } from "vitest";
import { IdleTimeoutModal } from "./IdleTimeoutModal";

afterEach(() => {
  cleanup();
});

describe("IdleTimeoutModal", () => {
  it("shows the countdown and stay control", () => {
    const onStay = vi.fn();
    const onSignOut = vi.fn();
    render(
      <IdleTimeoutModal
        open
        remainingMs={14500}
        idleLabel="1 minute (desk test)"
        onStay={onStay}
        onSignOut={onSignOut}
      />,
    );
    expect(screen.getByRole("alertdialog", { name: "Still at the desk?" })).toBeInTheDocument();
    expect(screen.getByText("15s")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Stay signed in" }));
    expect(onStay).toHaveBeenCalledOnce();
  });
});
