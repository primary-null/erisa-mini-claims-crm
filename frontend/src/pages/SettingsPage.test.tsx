import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import "@testing-library/jest-dom/vitest";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AuthProvider } from "../context/AuthContext";
import { LocalNotifyProvider } from "../context/LocalNotifyContext";
import { ThemeProvider } from "../context/ThemeContext";
import { DESK_PREFS_STORAGE_KEY } from "../lib/deskPrefs";
import { SettingsPage } from "./SettingsPage";

function installFetch(role: "admin" | "analyst", catalogAvailable = false) {
  let selection = { provider: "local", model: "llama3.2" };
  const catalog = [
    { name: "llama3.2", source: "local", tier: "compact", icon_hint: "cpu", fits_vram_hint: true },
    { name: "qwen:7b", source: "local", tier: "work", icon_hint: "gpu", fits_vram_hint: true },
    { name: "gemma:26b", source: "local", tier: "bulk", icon_hint: "gpu", fits_vram_hint: false },
    { name: "operator/CustomModel", source: "local", tier: null, icon_hint: "cloud", fits_vram_hint: false },
    { name: "hosted-summary", source: "zdr", tier: "work", icon_hint: "cloud", fits_vram_hint: true },
  ];
  const select = vi.fn((value: typeof selection) => { selection = value; });
  vi.stubGlobal(
    "fetch",
    vi.fn((input: RequestInfo | URL, options?: RequestInit) => {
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
      if (catalogAvailable && url === "/api/local/models/select" && options?.method === "POST") {
        select(JSON.parse(String(options.body)));
        return Promise.resolve(Response.json({ ok: true }));
      }
      if (catalogAvailable && url === "/api/local/models") {
        return Promise.resolve(Response.json({
          provider: selection.provider,
          selected_model: selection.model,
          zdr_configured: role === "admin",
          catalog,
        }));
      }
      if (url.includes("/api/local/runtime")) {
        return Promise.resolve(
          Response.json({
            llm_configured: true,
            llm_reachable: false,
            provider: selection.provider,
            llm_model: selection.model,
            llm_timeout_seconds: 120,
            ollama_detected: selection.provider === "local",
            warmup_recommended: true,
            cache: null,
            hardware: { gpu: "Example GPU 8GB", vram_gb: 8 },
          }),
        );
      }
      return Promise.resolve(Response.json({ detail: "Not Found" }, { status: 404 }));
    }),
  );
  return select;
}

function renderSettings(pollIntervalMs?: number) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <ThemeProvider>
        <AuthProvider>
          <LocalNotifyProvider pollIntervalMs={pollIntervalMs}>
            <SettingsPage />
          </LocalNotifyProvider>
        </AuthProvider>
      </ThemeProvider>
    </QueryClientProvider>,
  );
}

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("SettingsPage", () => {
  it("fails closed when the model catalog route is missing", async () => {
    installFetch("admin");
    renderSettings();

    expect(await screen.findByText("AI model list is not available yet.")).toBeInTheDocument();
    expect(screen.queryByRole("radio")).not.toBeInTheDocument();
  });

  it("shows an analyst the current model and tier without a selection control", async () => {
    const select = installFetch("analyst", true);
    renderSettings();

    expect(await screen.findByText("Compact")).toBeInTheDocument();
    expect(screen.getByText("Ask an admin to change models.")).toBeInTheDocument();
    expect(screen.getByText("Hosted AI is not set up.")).toBeInTheDocument();
    expect(screen.queryByRole("radio")).not.toBeInTheDocument();
    expect(select).not.toHaveBeenCalled();
  });

  it("lets an admin select local or hosted models and reloads the selection", async () => {
    const select = installFetch("admin", true);
    renderSettings(50);

    const work = await screen.findByRole("radio", { name: "qwen:7b" });
    expect(screen.getByText(/May exceed this server’s GPU memory/)).toBeInTheDocument();
    fireEvent.click(work);
    await waitFor(() => expect(work).toBeChecked());
    expect(select).toHaveBeenLastCalledWith({ provider: "local", model: "qwen:7b" });
    expect(await screen.findByText("Model: qwen:7b")).toBeInTheDocument();

    const generic = screen.getByRole("radio", { name: "operator/CustomModel" });
    fireEvent.click(generic);
    await waitFor(() => expect(generic).toBeChecked());
    expect(select).toHaveBeenLastCalledWith({ provider: "local", model: "operator/CustomModel" });

    const hosted = screen.getByRole("radio", { name: "hosted-summary" });
    fireEvent.click(hosted);
    await waitFor(() => expect(hosted).toBeChecked());
    expect(select).toHaveBeenLastCalledWith({ provider: "zdr", model: "hosted-summary" });
    expect(await screen.findByText("Model: hosted-summary")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Start model" })).not.toBeInTheDocument();
  });

  it("keeps Warm up off the claims desk and asks for desktop alerts only from the checkbox", async () => {
    installFetch("analyst");
    const requestPermission = vi.fn().mockResolvedValue("granted");
    vi.stubGlobal(
      "Notification",
      Object.assign(vi.fn(), {
        permission: "default" as NotificationPermission,
        requestPermission,
      }),
    );

    renderSettings();

    expect(await screen.findByRole("heading", { name: "Appearance" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Gray" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Split view" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Notifications" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "AI settings" })).toBeInTheDocument();
    expect(await screen.findByText("Local AI idle")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Start model" })).not.toBeInTheDocument();
    expect(screen.queryByText(/Example GPU/i)).not.toBeInTheDocument();
    expect(screen.getByText(/in-app alerts are always on/i)).toBeInTheDocument();
    expect(requestPermission).not.toHaveBeenCalled();

    fireEvent.click(
      screen.getByRole("checkbox", { name: /Desktop browser notifications/i }),
    );
    await waitFor(() => {
      expect(requestPermission).toHaveBeenCalledTimes(1);
    });
    expect(JSON.parse(localStorage.getItem(DESK_PREFS_STORAGE_KEY) ?? "")).toEqual({
      desktopAlerts: true,
    });
  });

  it("shows Warm up for an admin and does not nag when notifications are already blocked", async () => {
    installFetch("admin");
    const requestPermission = vi.fn().mockResolvedValue("denied");
    vi.stubGlobal(
      "Notification",
      Object.assign(vi.fn(), {
        permission: "denied" as NotificationPermission,
        requestPermission,
      }),
    );

    renderSettings();

    expect(await screen.findByRole("button", { name: "Start model" })).toBeInTheDocument();
    expect(
      screen.getByText("Desktop notifications are blocked in this browser."),
    ).toBeInTheDocument();
    expect(requestPermission).not.toHaveBeenCalled();

    fireEvent.click(
      screen.getByRole("checkbox", { name: /Desktop browser notifications/i }),
    );
    expect(requestPermission).not.toHaveBeenCalled();
    expect(screen.getByRole("checkbox", { name: /Desktop browser notifications/i })).not.toBeChecked();
  });
});
