import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import "@testing-library/jest-dom/vitest";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { AuthProvider } from "../context/AuthContext";
import type { GuideState } from "../lib/guide";
import { AppLayout } from "./AppLayout";
import { HelpTip } from "./HelpTip";

beforeAll(() => {
  HTMLDialogElement.prototype.showModal ??= function showModal(this: HTMLDialogElement) {
    this.setAttribute("open", "");
  };
  HTMLDialogElement.prototype.close ??= function close(this: HTMLDialogElement) {
    this.removeAttribute("open");
  };
});

type Patch = { guide?: GuideState | null };

function installUser(guide: GuideState | undefined, role = "analyst") {
  const patches: Patch[] = [];
  let current = guide;
  vi.stubGlobal(
    "fetch",
    vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes("/api/auth/me")) {
        if (init?.method === "PATCH") {
          const body = JSON.parse(String(init.body)) as Patch;
          patches.push(body);
          current = body.guide ?? { tour: "unseen", seen: [] };
        }
        return Promise.resolve(
          Response.json({
            user: { id: 2, email: "k.nguyen@erisarecovery.com", full_name: "K. Nguyen", role, guide: current },
            plan: { key: "desk", label: "Desk", can_upgrade: false },
          }),
        );
      }
      return Promise.resolve(Response.json({ detail: "Not Found" }, { status: 404 }));
    }),
  );
  return patches;
}

function QueuePage() {
  return (
    <div>
      <h1>Queue page</h1>
      <div data-tour="queue-views">
        Views <HelpTip topic="queue.views" vars={{ today: 54 }} />
      </div>
      <div data-tour="queue-summary">
        Summary <HelpTip topic="queue.summary" />
      </div>
    </div>
  );
}

function renderDesk() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={["/work-queue"]}>
        <AuthProvider>
          <Routes>
            <Route element={<AppLayout />}>
              <Route path="/work-queue" element={<QueuePage />} />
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
  sessionStorage.clear();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("first sign-in welcome", () => {
  it("offers the tour, and Not now asks again next sign-in", async () => {
    const patches = installUser({ tour: "unseen", seen: [] });
    renderDesk();

    const welcome = await screen.findByRole("dialog", { name: /want the quick tour/i });
    expect(welcome).toHaveTextContent("First time on the desk");
    // No tips pop up while the tour decision is pending.
    expect(screen.queryByText(/New here/)).toBeNull();

    fireEvent.click(within(welcome).getByRole("button", { name: "Not now" }));
    await waitFor(() => expect(patches[0]).toEqual({ guide: { tour: "later", seen: [] } }));
    expect(screen.queryByRole("dialog", { name: /quick tour/i })).toBeNull();

    // Then the Work Queue's first-visit tip opens once, and is remembered.
    expect(await screen.findByText("New here · Work Queue")).toBeInTheDocument();
    expect(screen.getByRole("dialog", { name: "Four queues, one list" })).toHaveTextContent(
      "54 claims on Work Today right now.",
    );
    await waitFor(() =>
      expect(patches.at(-1)).toEqual({ guide: { tour: "later", seen: ["work-queue"] } }),
    );
    fireEvent.click(screen.getByRole("button", { name: "Got it" }));
    expect(screen.queryByRole("dialog", { name: "Four queues, one list" })).toBeNull();
  });

  it("does not ask again after Skip", async () => {
    const patches = installUser({ tour: "unseen", seen: [] });
    renderDesk();
    fireEvent.click(await screen.findByRole("button", { name: "Skip, I'll explore" }));
    await waitFor(() => expect(patches[0]).toEqual({ guide: { tour: "skipped", seen: [] } }));
    expect(screen.queryByRole("dialog", { name: /quick tour/i })).toBeNull();
  });

  it("stays quiet for an API without guide support", async () => {
    installUser(undefined);
    renderDesk();
    expect(await screen.findByRole("heading", { name: "Queue page" })).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.queryByText(/New here/)).toBeNull();
  });
});

describe("? help tips", () => {
  it("stay closed on a visited area and open one at a time on click", async () => {
    installUser({ tour: "done", seen: ["work-queue"] });
    renderDesk();
    const views = await screen.findByRole("button", { name: "Help: Four queues, one list" });
    expect(screen.queryByRole("dialog")).toBeNull();

    fireEvent.click(views);
    expect(views).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByRole("dialog", { name: "Four queues, one list" })).not.toHaveTextContent("New here");

    fireEvent.click(screen.getByRole("button", { name: "Help: Counts you can click" }));
    expect(screen.queryByRole("dialog", { name: "Four queues, one list" })).toBeNull();
    expect(screen.getByRole("dialog", { name: "Counts you can click" })).toBeInTheDocument();

    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("dialog", { name: "Counts you can click" })).toBeNull();
  });
});

describe("help menu", () => {
  it("lists tips & tricks for the user's role", async () => {
    installUser({ tour: "done", seen: ["work-queue"] });
    renderDesk();
    fireEvent.click(await screen.findByRole("button", { name: "Help" }));
    const menu = screen.getByRole("menu", { name: "Help" });
    expect(within(menu).getByRole("menuitem", { name: "Replay the tour" })).toBeInTheDocument();
    expect(within(menu).getByText("Tip of the day")).toBeInTheDocument();

    fireEvent.click(within(menu).getByRole("menuitem", { name: "Tips & tricks" }));
    const tips = screen.getByRole("dialog", { name: "Tips & tricks" });
    expect(within(tips).getByText("Jump anywhere")).toBeInTheDocument();
    expect(within(tips).queryByText("Reload the sample data")).toBeNull();
  });

  it("reopens this page's first-visit tip on request", async () => {
    installUser({ tour: "done", seen: ["work-queue"] });
    renderDesk();
    fireEvent.click(await screen.findByRole("button", { name: "Help" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Show the Work Queue tip" }));
    expect(await screen.findByText("New here · Work Queue")).toBeInTheDocument();
  });
});

describe("guided tour", () => {
  it("walks spotlighted steps and records an early exit as skipped", async () => {
    vi.spyOn(Element.prototype, "getClientRects").mockImplementation(
      () => [new DOMRect(10, 10, 100, 20)] as unknown as DOMRectList,
    );
    Element.prototype.scrollIntoView ??= () => undefined;
    const patches = installUser({ tour: "unseen", seen: [] });
    renderDesk();

    fireEvent.click(await screen.findByRole("button", { name: "Start the tour" }));
    const tour = await screen.findByTestId("guide-tour");
    expect(
      await within(tour).findByRole("heading", { name: "Your claims desk in two minutes" }),
    ).toBeInTheDocument();
    expect(within(tour).getByText(/Tour · 1 of \d+/)).toBeInTheDocument();

    fireEvent.keyDown(window, { key: "ArrowRight" });
    expect(
      await within(tour).findByRole("heading", { name: "Start each day on Work Today" }),
    ).toBeInTheDocument();
    await waitFor(() => expect(tour.querySelector(".guide-spot")).not.toBeNull());

    await act(async () => {
      fireEvent.keyDown(window, { key: "Escape" });
    });
    expect(screen.queryByTestId("guide-tour")).toBeNull();
    await waitFor(() =>
      expect(patches.at(-1)).toEqual({ guide: { tour: "skipped", seen: ["work-queue"] } }),
    );
  });

  it("keeps a finished tour on record when a replay is left early", async () => {
    const patches = installUser({ tour: "done", seen: ["work-queue"] });
    renderDesk();
    fireEvent.click(await screen.findByRole("button", { name: "Help" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Replay the tour" }));
    await screen.findByTestId("guide-tour");
    await act(async () => {
      fireEvent.keyDown(window, { key: "Escape" });
    });
    await waitFor(() =>
      expect(patches.at(-1)).toEqual({ guide: { tour: "done", seen: ["work-queue"] } }),
    );
  });
});
