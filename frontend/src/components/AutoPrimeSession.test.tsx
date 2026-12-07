import { act, cleanup, render } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "../lib/api";
import type { LocalRuntime } from "../types/api";
import { AutoPrimeSession } from "./AutoPrimeSession";

const cold: LocalRuntime = {
  llm_configured: true,
  llm_reachable: false,
  llm_model: "llama3.2",
  llm_timeout_seconds: 120,
  ollama_detected: true,
  warmup_recommended: true,
  cache: null,
  hardware: null,
};

const warm: LocalRuntime = {
  ...cold,
  llm_reachable: true,
  ollama_detected: false,
  warmup_recommended: false,
};

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe("AutoPrimeSession", () => {
  it("does not prime before the dwell or without a session", async () => {
    vi.useFakeTimers();
    const getRuntime = vi.spyOn(api, "getLocalRuntime").mockResolvedValue(cold);
    const warmup = vi.spyOn(api, "warmupLocalRuntime");

    render(<AutoPrimeSession sessionKey={null} delayMs={8_000} />);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(8_000);
    });
    expect(getRuntime).not.toBeCalled();
    expect(warmup).not.toBeCalled();

    render(<AutoPrimeSession sessionKey="analyst-1" delayMs={8_000} />);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(7_999);
    });
    expect(getRuntime).not.toBeCalled();
  });

  it("primes once after dwell when the local model is cold", async () => {
    vi.useFakeTimers();
    vi.spyOn(api, "getLocalRuntime").mockResolvedValue(cold);
    const warmup = vi
      .spyOn(api, "warmupLocalRuntime")
      .mockResolvedValue({ ok: true, warm: true, llm_model: "llama3.2" });

    render(<AutoPrimeSession sessionKey="analyst-1" delayMs={8_000} />);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(8_000);
    });
    expect(warmup).toHaveBeenCalledTimes(1);
  });

  it("skips warmup when the model is already warm", async () => {
    vi.useFakeTimers();
    vi.spyOn(api, "getLocalRuntime").mockResolvedValue(warm);
    const warmup = vi.spyOn(api, "warmupLocalRuntime");

    render(<AutoPrimeSession sessionKey="analyst-1" delayMs={8_000} />);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(8_000);
    });
    expect(warmup).not.toBeCalled();
  });

  it("cancels the dwell on logout", async () => {
    vi.useFakeTimers();
    const getRuntime = vi.spyOn(api, "getLocalRuntime").mockResolvedValue(cold);
    const warmup = vi.spyOn(api, "warmupLocalRuntime");

    const { rerender } = render(
      <AutoPrimeSession sessionKey="analyst-1" delayMs={8_000} />,
    );
    rerender(<AutoPrimeSession sessionKey={null} delayMs={8_000} />);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(8_000);
    });
    expect(getRuntime).not.toBeCalled();
    expect(warmup).not.toBeCalled();
  });
});
