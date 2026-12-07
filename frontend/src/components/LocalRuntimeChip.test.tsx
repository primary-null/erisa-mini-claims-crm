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

    expect(await screen.findByText("Local AI cold")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Warm up" })).not.toBeInTheDocument();
    expect(screen.queryByText(/RTX 4070/i)).not.toBeInTheDocument();
  });

  it("renders 'Local AI off' and hides Warm up when unconfigured", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(() =>
        Promise.resolve(
          Response.json({
            llm_configured: false,
            llm_reachable: false,
            llm_model: null,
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

    expect(await screen.findByText("Local AI off")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Warm up" })).not.toBeInTheDocument();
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

    expect(await screen.findByText("Local AI cold")).toBeInTheDocument();
    expect(screen.queryByText(/Example Laptop/i)).not.toBeInTheDocument();

    const warmupBtn = screen.getByRole("button", { name: "Warm up" });
    expect(warmupBtn).toHaveAttribute(
      "title",
      "Load llama3.2 into VRAM (can take ~90s on a compact GPU)",
    );

    await user.click(warmupBtn);
    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Warming…" })).toBeDisabled();
    });
    expect(screen.getByRole("log", { name: "Model warm-up" })).toBeInTheDocument();
    expect(screen.getByText(/POST \/api\/local\/warmup for llama3.2/)).toBeInTheDocument();
    expect(screen.getByText(/Example GPU 8GB/)).toBeInTheDocument();

    warm = true;
    deferred.resolve?.(
      Response.json({ ok: true, llm_model: "llama3.2", warm: true }),
    );

    expect(await screen.findByText("Local AI · llama3.2")).toBeInTheDocument();
    expect(
      await screen.findByText("Local AI is reachable (llama3.2)"),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Warm up" })).toBeEnabled();
  });
});
