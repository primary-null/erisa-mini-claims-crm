import "@testing-library/jest-dom/vitest";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { LocalNotifyProvider } from "../context/LocalNotifyContext";
import { LocalNotifyHost } from "./LocalNotifyHost";
import { LocalRuntimeChip } from "./LocalRuntimeChip";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("LocalRuntimeChip", () => {
  it("hides Warm up for desk users even when the model is cold", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(() =>
        Promise.resolve(
          Response.json({
            llm_configured: true,
            llm_reachable: false,
            llm_model: "llama3.2",
            llm_timeout_seconds: 120,
            ollama_detected: true,
            warmup_recommended: true,
            cache: null,
            hardware: { gpu: "Example GPU 8GB", vram_gb: 8 },
          }),
        ),
      ),
    );

    render(
      <LocalNotifyProvider>
        <LocalRuntimeChip />
      </LocalNotifyProvider>,
    );

    expect(await screen.findByText("Local AI idle")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Start model" })).not.toBeInTheDocument();
    expect(screen.queryByText(/RTX 4070/i)).not.toBeInTheDocument();
  });

  it.each([
    { configured: false, reachable: false, label: "Local AI off" },
    { configured: true, reachable: null, label: "Local AI status unknown" },
  ])("hides Start model for $label without detected Ollama", async ({ configured, reachable, label }) => {
    vi.stubGlobal(
      "fetch",
      vi.fn(() =>
        Promise.resolve(
          Response.json({
            llm_configured: configured,
            llm_reachable: reachable,
            llm_model: configured ? "custom-model" : null,
            ollama_detected: false,
            llm_timeout_seconds: 120,
            warmup_recommended: false,
            cache: null,
            hardware: { gpu: "Example GPU 8GB", vram_gb: 8 },
          }),
        ),
      ),
    );

    render(
      <LocalNotifyProvider>
        <LocalRuntimeChip manualWarmup />
      </LocalNotifyProvider>,
    );

    expect(await screen.findByText(label)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Start model" })).not.toBeInTheDocument();
  });

  it("lets operations warm up when warmup is recommended", async () => {
    let warm = false;
    const deferred: { resolve?: (value: Response) => void } = {};

    const fetchMock = vi.fn((path: string, options?: RequestInit) => {
      if (path === "/api/local/runtime") {
        return Promise.resolve(
          Response.json({
            llm_configured: true,
            llm_reachable: warm,
            llm_model: "llama3.2",
            llm_timeout_seconds: 120,
            ollama_detected: true,
            warmup_recommended: !warm,
            cache: { entries: 2 },
            hardware: { host: "Example Laptop", gpu: "Example GPU 8GB" },
          }),
        );
      }
      if (path === "/api/local/warmup" && options?.method === "POST") {
        return new Promise<Response>((resolve) => {
          deferred.resolve = resolve;
        });
      }
      throw new Error(`Unexpected request ${path}`);
    });
    vi.stubGlobal("fetch", fetchMock);

    const user = userEvent.setup();
    render(
      <LocalNotifyProvider>
        <LocalRuntimeChip manualWarmup />
        <LocalNotifyHost />
      </LocalNotifyProvider>,
    );

    expect(await screen.findByText("Local AI idle")).toBeInTheDocument();
    expect(screen.queryByText(/Example Laptop/i)).not.toBeInTheDocument();

    const warmupBtn = screen.getByRole("button", { name: "Start model" });
    expect(warmupBtn).toHaveAttribute(
      "title",
      "Start llama3.2 now (may take up to 90 seconds)",
    );

    await user.click(warmupBtn);
    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Starting…" })).toBeDisabled();
    });
    expect(screen.getByRole("log", { name: "AI startup progress" })).toBeInTheDocument();
    expect(screen.getByText(/Starting llama3.2…/)).toBeInTheDocument();
    expect(screen.getByText(/Example GPU 8GB/)).toBeInTheDocument();

    warm = true;
    deferred.resolve?.(
      Response.json({ ok: true, llm_model: "llama3.2", warm: true }),
    );

    expect(await screen.findByText("Local AI · llama3.2")).toBeInTheDocument();
    expect(
      await screen.findByText("Local AI is ready (llama3.2)"),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Start model" })).toBeEnabled();
  });
});
