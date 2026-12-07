import "@testing-library/jest-dom/vitest";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { LocalNotifyProvider, useLocalNotify } from "../context/LocalNotifyContext";
import { api } from "../lib/api";
import type { LocalRuntime, LocalWarmupResponse } from "../types/api";
import { LocalAiGenerate } from "./LocalAiGenerate";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const readyRuntime: LocalRuntime = {
  llm_configured: true,
  llm_reachable: true,
  llm_model: "llama3.2",
  llm_timeout_seconds: 120,
  warmup_recommended: false,
  cache: null,
  hardware: null,
};

function TestRuntimeReady() {
  const { runtime } = useLocalNotify();
  return runtime ? <span>Runtime checked</span> : null;
}

async function renderAction(runtime: LocalRuntime) {
  vi.spyOn(api, "getLocalRuntime").mockResolvedValue(runtime);
  const generate = vi.fn();
  const onError = vi.fn();
  render(
    <LocalNotifyProvider>
      <TestRuntimeReady />
      <LocalAiGenerate
        label="Generate Summary"
        className=""
        pending={false}
        onGenerate={(prepareRuntime) => {
          void prepareRuntime().then(() => generate(), onError);
        }}
      />
    </LocalNotifyProvider>,
  );
  await screen.findByText("Runtime checked");
  return { generate, onError, user: userEvent.setup() };
}

describe("LocalAiGenerate", () => {
  it("shows the hosted runtime model and generates without warming Ollama", async () => {
    const warmup = vi.spyOn(api, "warmupLocalRuntime");
    const { generate, user } = await renderAction({
      ...readyRuntime,
      provider: "zdr",
      llm_model: "hosted-summary",
      warmup_recommended: true,
    });
    const button = screen.getByRole("button", { name: "Generate Summary" });
    expect(button).toHaveAttribute("title", "Generate Summary using hosted-summary");
    await user.click(button);
    await waitFor(() => expect(generate).toHaveBeenCalledOnce());
    expect(warmup).not.toHaveBeenCalled();
  });

  it.each([
    { reachable: false, recommended: false },
    { reachable: true, recommended: true },
  ])("waits for warm-up before generating (%o)", async ({ reachable, recommended }) => {
    let finishWarmup!: (result: LocalWarmupResponse) => void;
    const warmup = vi.spyOn(api, "warmupLocalRuntime").mockImplementation(
      () => new Promise((resolve) => { finishWarmup = resolve; }),
    );
    const { generate, user } = await renderAction({
      ...readyRuntime,
      llm_reachable: reachable,
      warmup_recommended: recommended,
    });

    await user.click(screen.getByRole("button", { name: "Generate Summary" }));

    expect(warmup).toHaveBeenCalledExactlyOnceWith();
    expect(screen.getByRole("button", { name: "Preparing summary…" })).toBeDisabled();
    expect(generate).not.toHaveBeenCalled();

    finishWarmup({ ok: true, warm: true, llm_model: "llama3.2" });
    await waitFor(() => expect(generate).toHaveBeenCalledTimes(1));
  });

  it("generates directly when the runtime is ready", async () => {
    const warmup = vi.spyOn(api, "warmupLocalRuntime");
    const { generate, user } = await renderAction(readyRuntime);

    await user.click(screen.getByRole("button", { name: "Generate Summary" }));

    expect(generate).toHaveBeenCalledTimes(1);
    expect(warmup).not.toHaveBeenCalled();
  });

  it("uses the page fallback when local AI is unconfigured", async () => {
    const warmup = vi.spyOn(api, "warmupLocalRuntime");
    const { generate, onError, user } = await renderAction({
      ...readyRuntime,
      llm_configured: false,
      llm_reachable: false,
      llm_model: null,
    });

    await user.click(screen.getByRole("button", { name: "Generate Summary" }));

    expect(onError).toHaveBeenCalledTimes(1);
    expect(warmup).not.toHaveBeenCalled();
    expect(generate).not.toHaveBeenCalled();
  });

  it("allows a retry after warm-up fails", async () => {
    const warmup = vi.spyOn(api, "warmupLocalRuntime")
      .mockResolvedValueOnce({ ok: false, warm: false, llm_model: "llama3.2" })
      .mockResolvedValueOnce({ ok: true, warm: true, llm_model: "llama3.2" });
    const { generate, onError, user } = await renderAction({
      ...readyRuntime,
      warmup_recommended: true,
    });

    await user.click(screen.getByRole("button", { name: "Generate Summary" }));
    expect(onError).toHaveBeenCalledTimes(1);
    expect(generate).not.toHaveBeenCalled();

    await user.click(screen.getByRole("button", { name: "Generate Summary" }));
    expect(warmup).toHaveBeenCalledTimes(2);
    expect(generate).toHaveBeenCalledTimes(1);
  });
});
