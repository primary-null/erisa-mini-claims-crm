import "@testing-library/jest-dom/vitest";
import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ThemeProvider } from "../context/ThemeContext";
import { LoginPage } from "./LoginPage";

const { login } = vi.hoisted(() => ({ login: vi.fn() }));
vi.mock("../context/AuthContext", () => ({
  useAuth: () => ({ user: null, isLoading: false, login, serverError: null }),
}));

afterEach(() => {
  cleanup();
  vi.unstubAllEnvs();
  login.mockReset();
});

function renderLogin() {
  render(
    <MemoryRouter>
      <ThemeProvider>
        <LoginPage />
      </ThemeProvider>
    </MemoryRouter>,
  );
}

describe("LoginPage", () => {
  it("shows only the regular sign-in form outside development", () => {
    vi.stubEnv("DEV", false);

    renderLogin();

    expect(screen.getByRole("button", { name: "Sign in" })).toBeEnabled();
    expect(screen.queryByText("Demo accounts")).not.toBeInTheDocument();
    expect(screen.queryByText(/create an? account/i)).not.toBeInTheDocument();
  });

  it("allows one-click demo sign-in in development", async () => {
    vi.stubEnv("DEV", true);
    login.mockResolvedValue({ id: 1, role: "analyst" });

    renderLogin();
    const demoAccounts = within(screen.getByRole("list"));
    await userEvent.click(demoAccounts.getAllByRole("button", { name: "Sign in" })[0]);

    expect(login).toHaveBeenCalledExactlyOnceWith("k.nguyen@erisarecovery.com", "AnalystDemo!1");
  });
});
