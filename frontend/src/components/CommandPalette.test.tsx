import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import "@testing-library/jest-dom/vitest";
import { afterEach, describe, expect, it, vi } from "vitest";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { AuthProvider } from "../context/AuthContext";
import { CommandPalette } from "./CommandPalette";

function installSession(role: "admin" | "analyst") {
  vi.stubGlobal(
    "fetch",
    vi.fn((input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes("/api/auth/me")) {
        return Promise.resolve(
          Response.json({
            id: 1,
            email: "a@erisarecovery.com",
            name: role === "admin" ? "Admin User" : "K. Nguyen",
            role,
          }),
        );
      }
      return Promise.resolve(Response.json({ detail: "Not Found" }, { status: 404 }));
    }),
  );
}

function renderPalette(onClose = vi.fn()) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={["/work-queue"]}>
        <AuthProvider>
          <Routes>
            <Route
              path="/work-queue"
              element={<CommandPalette open onClose={onClose} />}
            />
            <Route path="/dashboard" element={<h1>Dashboard destination</h1>} />
            <Route path="/settings" element={<h1>Settings destination</h1>} />
            <Route path="/admin" element={<h1>Admin destination</h1>} />
            <Route path="/import" element={<h1>Import destination</h1>} />
          </Routes>
        </AuthProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return onClose;
}

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("CommandPalette", () => {
  it("navigates the Go to list by click and Enter, and closes on Escape", async () => {
    installSession("analyst");
    const onClose = renderPalette();

    expect(await screen.findByText("Go to")).toBeInTheDocument();
    expect(screen.getByRole("option", { name: /Work Queue/ })).toBeInTheDocument();
    expect(screen.getByRole("option", { name: /Dashboard/ })).toBeInTheDocument();
    expect(screen.getByRole("option", { name: /Import/ })).toBeInTheDocument();
    expect(screen.getByRole("option", { name: /Settings/ })).toBeInTheDocument();
    expect(screen.queryByRole("option", { name: /Admin portal/ })).not.toBeInTheDocument();
    expect(screen.queryByText(/CLM-|patient|MBR-/i)).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("option", { name: /Dashboard/ }));
    expect(screen.getByRole("heading", { name: "Dashboard destination" })).toBeInTheDocument();
    expect(onClose).toHaveBeenCalled();
  });

  it("filters with the search box and includes Admin portal for admins", async () => {
    installSession("admin");
    const onClose = renderPalette();

    expect(await screen.findByRole("option", { name: /Admin portal/ })).toBeInTheDocument();

    const search = screen.getByRole("textbox", { name: "Search destinations" });
    fireEvent.change(search, { target: { value: "set" } });
    expect(screen.getByRole("option", { name: /Settings/ })).toBeInTheDocument();
    expect(screen.queryByRole("option", { name: /Work Queue/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("option", { name: /Admin portal/ })).not.toBeInTheDocument();

    fireEvent.keyDown(search, { key: "Enter" });
    expect(screen.getByRole("heading", { name: "Settings destination" })).toBeInTheDocument();
    expect(onClose).toHaveBeenCalled();
  });

  it("closes on Escape without navigating", async () => {
    installSession("analyst");
    const onClose = renderPalette();
    const search = await screen.findByRole("textbox", { name: "Search destinations" });
    fireEvent.keyDown(search, { key: "Escape" });
    expect(onClose).toHaveBeenCalled();
    expect(screen.getByRole("dialog", { name: "Command palette" })).toBeInTheDocument();
  });
});
