import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import "@testing-library/jest-dom/vitest";
import { afterEach, describe, expect, it, vi } from "vitest";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { AuthProvider } from "../context/AuthContext";
import { AppLayout } from "./AppLayout";

function installAnalyst() {
  vi.stubGlobal(
    "fetch",
    vi.fn((input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes("/api/auth/me")) {
        return Promise.resolve(
          Response.json({
            id: 2,
            email: "k.nguyen@erisarecovery.com",
            name: "K. Nguyen",
            role: "analyst",
          }),
        );
      }
      if (url.includes("/api/local/runtime")) {
        return Promise.resolve(
          Response.json({
            llm_configured: true,
            llm_reachable: true,
            llm_model: "llama3.2",
            warmup_recommended: false,
          }),
        );
      }
      return Promise.resolve(Response.json({ detail: "Not Found" }, { status: 404 }));
    }),
  );
}

function renderDesk() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={["/work-queue"]}>
        <AuthProvider>
          <Routes>
            <Route element={<AppLayout />}>
              <Route path="/work-queue" element={<h1>Queue destination</h1>} />
              <Route path="/settings" element={<h1>Settings destination</h1>} />
              <Route path="/dashboard" element={<h1>Dashboard destination</h1>} />
              <Route path="/import" element={<h1>Import destination</h1>} />
            </Route>
          </Routes>
        </AuthProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("AppLayout settings cog", () => {
  it("navigates an analyst to Settings from the header cog, not only the name menu", async () => {
    installAnalyst();
    renderDesk();

    expect(await screen.findByRole("heading", { name: "Queue destination" })).toBeInTheDocument();
    const cog = screen.getByTestId("settings-link");
    expect(cog).toHaveAttribute("href", "/settings");
    expect(cog).toHaveAccessibleName("Settings");
    fireEvent.click(cog);
    expect(screen.getByRole("heading", { name: "Settings destination" })).toBeInTheDocument();
  });
});
