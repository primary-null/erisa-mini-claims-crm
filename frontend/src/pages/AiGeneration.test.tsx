import "@testing-library/jest-dom/vitest";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { LocalNotifyProvider } from "../context/LocalNotifyContext";
import { ClaimDetailPage } from "./ClaimDetailPage";
import { DashboardPage } from "./DashboardPage";

const detail = "Model 'llama3.1' is not available on the AI server at localhost.";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("AI generation", () => {
  it.each([
    {
      url: "/claims/123",
      path: "/claims/:id",
      Page: ClaimDetailPage,
      data: "/api/claims/123",
      generate: "/api/claims/123/ai-summary",
      warmupOk: false,
    },
    {
      url: "/dashboard",
      path: "/dashboard",
      Page: DashboardPage,
      data: "/api/dashboard/recovery",
      generate: "/api/dashboard/ai-narrative",
      warmupOk: true,
    },
  ])("shows the chat error on $url after advisory warm-up", async ({
    url, path, Page, data, generate, warmupOk,
  }) => {
    const warmupPath = "/api/local/warmup";
    const requests: string[] = [];
    vi.stubGlobal("fetch", vi.fn(async (input: string, options?: RequestInit) => {
      if (input === "/api/local/runtime") {
        return Response.json({
          llm_configured: true, llm_reachable: true, llm_model: "llama3.1",
          warmup_recommended: true,
        });
      }
      if (input === data) return Response.json({});
      expect(options?.method).toBe("POST");
      requests.push(input);
      if (input === warmupPath) return Response.json({ ok: warmupOk, warm: false });
      expect(input).toBe(generate);
      return Response.json({ detail }, { status: 502 });
    }));

    render(
      <QueryClientProvider client={new QueryClient()}>
        <MemoryRouter initialEntries={[url]}>
          <LocalNotifyProvider>
            <Routes>
              <Route path={path} element={<Page />} />
            </Routes>
          </LocalNotifyProvider>
        </MemoryRouter>
      </QueryClientProvider>,
    );

    const button = await screen.findByRole("button", { name: "Generate Summary" });
    await waitFor(() => expect(button).toHaveAttribute("title", "Generate Summary using llama3.1"));
    await userEvent.click(button);

    expect(await screen.findByText((text) => text.startsWith(detail))).toBeVisible();
    expect(requests).toEqual([warmupPath, generate]);
    expect(button).toBeEnabled();
  });
});
