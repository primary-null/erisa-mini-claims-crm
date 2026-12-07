import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import "@testing-library/jest-dom/vitest";
import { afterEach, describe, expect, it, vi } from "vitest";
import { useHoverMetric } from "./HoverMetric";

afterEach(() => {
  cleanup();
});

function PairHovers() {
  const a = useHoverMetric("alpha cash");
  const b = useHoverMetric("beta flag");
  return (
    <>
      <span data-testid="a" tabIndex={0} {...a.trigger}>
        A
      </span>
      <span data-testid="b" tabIndex={0} {...b.trigger}>
        B
      </span>
      {a.popover}
      {b.popover}
    </>
  );
}

describe("useHoverMetric", () => {
  it("keeps only one tooltip visible when a second hover starts", async () => {
    render(<PairHovers />);

    fireEvent.mouseEnter(screen.getByTestId("a"));
    await waitFor(() => {
      expect(screen.getByText("alpha cash")).not.toHaveAttribute("hidden");
    });

    fireEvent.mouseEnter(screen.getByTestId("b"));
    expect(screen.getByText("alpha cash")).toHaveAttribute("hidden");
    await waitFor(() => {
      expect(screen.getByText("beta flag")).not.toHaveAttribute("hidden");
    });
    expect(screen.getByText("alpha cash")).toHaveAttribute("hidden");
  });

  it("toggles a stamp tooltip on click when the pointer cannot hover", () => {
    vi.stubGlobal(
      "matchMedia",
      (query: string) =>
        ({
          matches: false,
          media: query,
          onchange: null,
          addListener() {},
          removeListener() {},
          addEventListener() {},
          removeEventListener() {},
          dispatchEvent() {
            return false;
          },
        }) as unknown as MediaQueryList,
    );

    render(<PairHovers />);
    fireEvent.click(screen.getByTestId("a"));
    expect(screen.getByText("alpha cash")).not.toHaveAttribute("hidden");
    fireEvent.click(screen.getByTestId("a"));
    expect(screen.getByText("alpha cash")).toHaveAttribute("hidden");
  });
});
