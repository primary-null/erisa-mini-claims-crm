import "@testing-library/jest-dom/vitest";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter, useLocation } from "react-router-dom";
import { afterEach, expect, it, vi } from "vitest";
import { WorkQueuePage } from "./WorkQueuePage";

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

function CurrentSearch() {
  return <output aria-label="Current search params">{useLocation().search}</output>;
}

it("keeps a tab change made while a search update is pending", async () => {
  vi.useFakeTimers();
  vi.stubGlobal("fetch", vi.fn(async () => Response.json({ items: [], total: 0 })));
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={["/claims?view=today"]}>
        <WorkQueuePage />
        <CurrentSearch />
      </MemoryRouter>
    </QueryClientProvider>,
  );

  fireEvent.change(screen.getByRole("searchbox", { name: "Search claims" }), {
    target: { value: "follow up" },
  });
  await act(() => vi.advanceTimersByTimeAsync(200));
  const tab = screen.getByRole("tab", { name: /Data Exceptions/ });
  fireEvent.click(tab);
  await act(() => vi.advanceTimersByTimeAsync(50));

  const params = new URLSearchParams(screen.getByLabelText("Current search params").textContent);
  expect(params.get("q")).toBe("follow up");
  expect(params.get("view")).toBe("exceptions");
  expect(tab).toHaveAttribute("aria-selected", "true");
});
