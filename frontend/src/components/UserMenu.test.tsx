import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import "@testing-library/jest-dom/vitest";
import { afterEach, describe, expect, it, vi } from "vitest";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { AuthProvider } from "../context/AuthContext";
import { UserMenu } from "./UserMenu";

function installSession(role: "admin" | "analyst") {
  vi.stubGlobal(
    "fetch",
    vi.fn((input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes("/api/auth/me")) {
        return Promise.resolve(
          Response.json({
            id: 1,
            email:
              role === "admin"
                ? "admin@erisarecovery.com"
                : "k.nguyen@erisarecovery.com",
            name: role === "admin" ? "Admin User" : "K. Nguyen",
            role,
          }),
        );
      }
      if (url.includes("/api/auth/logout")) {
        return Promise.resolve(Response.json({ ok: true }));
      }
      return Promise.resolve(Response.json({ detail: "Not Found" }, { status: 404 }));
    }),
  );
}

function renderMenu() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={["/work-queue"]}>
        <AuthProvider>
          <Routes>
            <Route path="/work-queue" element={<UserMenu />} />
            <Route path="/settings" element={<h1>Settings destination</h1>} />
            <Route path="/admin" element={<h1>Admin destination</h1>} />
            <Route path="/login" element={<h1>Login destination</h1>} />
          </Routes>
        </AuthProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("UserMenu", () => {
  it("opens Settings and Sign out for an analyst and hides the admin portal", async () => {
    installSession("analyst");
    renderMenu();

    const account = await screen.findByRole("button", { name: /K\. Nguyen/ });
    fireEvent.click(account);

    expect(screen.getByRole("menuitem", { name: "Settings" })).toBeInTheDocument();
    expect(screen.getByRole("menuitem", { name: "Sign out" })).toBeInTheDocument();
    expect(screen.queryByRole("menuitem", { name: "Admin portal" })).not.toBeInTheDocument();
    expect(screen.getByRole("menuitem", { name: "Settings" })).toHaveFocus();
    fireEvent.keyDown(document.activeElement!, { key: "ArrowDown" });
    expect(screen.getByRole("menuitem", { name: "Sign out" })).toHaveFocus();

    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("menu")).not.toBeInTheDocument();
    expect(account).toHaveFocus();

    fireEvent.click(account);
    fireEvent.mouseDown(document.body);
    expect(screen.queryByRole("menu")).not.toBeInTheDocument();

    fireEvent.click(account);
    fireEvent.click(screen.getByRole("menuitem", { name: "Settings" }));
    expect(screen.getByRole("heading", { name: "Settings destination" })).toBeInTheDocument();
  });

  it("offers the admin portal above Settings for an admin", async () => {
    installSession("admin");
    renderMenu();

    fireEvent.click(await screen.findByRole("button", { name: /Admin User/ }));
    const items = screen.getAllByRole("menuitem").map((item) => item.textContent);
    expect(items[0]).toBe("Admin portal");
    expect(items[1]).toBe("Settings");

    fireEvent.click(screen.getByRole("menuitem", { name: "Admin portal" }));
    expect(screen.getByRole("heading", { name: "Admin destination" })).toBeInTheDocument();
  });
});
