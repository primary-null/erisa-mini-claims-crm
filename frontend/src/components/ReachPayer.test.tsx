import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import "@testing-library/jest-dom/vitest";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, expect, it, vi } from "vitest";
import { LocalNotifyProvider } from "../context/LocalNotifyContext";
import { ClaimDetailPage } from "../pages/ClaimDetailPage";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

it("logs call and text activity and keeps manual activity submission available", async () => {
  const activities: { type: string; note: string }[] = [];
  let channel: "voice" | "sms" | undefined;
  const claimPath = "/api/claims/42";
  const fetchMock = vi.fn((path: string, options: RequestInit) => {
    if (path === `${claimPath}/comms/call`) {
      channel = "voice";
      activities.push({ type: "Call", note: "Outbound call initiated" });
      return Promise.resolve(Response.json({}, { status: 201 }));
    }
    if (path === `${claimPath}/comms/sms`) {
      channel = "sms";
      activities.push({ type: "Chat", note: "Please confirm receipt" });
      return Promise.resolve(Response.json({}, { status: 201 }));
    }
    if (path === `${claimPath}/comms`) {
      return Promise.resolve(Response.json(channel ? [{ provider: "stub", status: "logged", channel }] : []));
    }
    if (path === `${claimPath}/activities`) {
      const activity = JSON.parse(String(options.body));
      activities.push(activity);
      return Promise.resolve(Response.json(activity, { status: 201 }));
    }
    if (path === claimPath) {
      return Promise.resolve(Response.json({
        id: 42,
        claim_number: "TEST-42",
        payer_name: "Pioneer Mutual Health",
        status: "In Review",
        activities: activities.map((activity, index) => ({ ...activity, id: index + 1 })),
      }));
    }
    throw new Error(`Unexpected request ${path}`);
  });
  vi.stubGlobal("fetch", fetchMock);
  const open = vi.spyOn(window, "open").mockReturnValue(null);
  const user = userEvent.setup();
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={queryClient}>
      <LocalNotifyProvider enabled={false}>
        <MemoryRouter initialEntries={["/claims/42"]}>
          <Routes>
            <Route path="/claims/:id" element={<ClaimDetailPage />} />
            <Route path="/work-queue" element={<p>Queue</p>} />
          </Routes>
        </MemoryRouter>
      </LocalNotifyProvider>
    </QueryClientProvider>,
  );

  const card = within(await screen.findByRole("region", { name: "Reach payer" }));
  const number = card.getByLabelText("Payer number (E.164)");
  const call = card.getByRole("button", { name: "Call" });
  const text = card.getByRole("button", { name: "Text" });
  expect(number).toHaveValue("+15551210001");
  await user.clear(number);
  expect(call).toBeDisabled();
  expect(text).toBeDisabled();
  expect(card.getByText("Add an E.164 number")).toBeInTheDocument();

  await user.type(number, "+15551210006");
  await user.click(call);
  expect(await screen.findByText("Outbound call initiated")).toBeInTheDocument();
  expect(await card.findByText(/stub \/ logged \/ voice/)).toBeInTheDocument();
  expect(open).toHaveBeenCalledWith("tel:+15551210006", "_self");
  expect(fetchMock).toHaveBeenCalledWith(`${claimPath}/comms/call`, expect.objectContaining({
    method: "POST",
    credentials: "include",
    body: JSON.stringify({ to_e164: "+15551210006" }),
  }));

  expect(text).toBeDisabled();
  await user.type(card.getByLabelText("Your desk (optional on stub)"), "+15551210999");
  await user.type(card.getByLabelText("Text message"), "Please confirm receipt");
  await user.click(text);
  expect(await screen.findByText("Please confirm receipt", { selector: "p" })).toBeInTheDocument();
  expect(await card.findByText(/stub \/ logged \/ sms/)).toBeInTheDocument();
  expect(open).toHaveBeenCalledWith(
    `sms:+15551210006?body=${encodeURIComponent("Please confirm receipt")}`,
    "_self",
  );
  expect(fetchMock).toHaveBeenCalledWith(`${claimPath}/comms/sms`, expect.objectContaining({
    method: "POST",
    credentials: "include",
    body: JSON.stringify({
      to_e164: "+15551210006",
      from_e164: "+15551210999",
      body: "Please confirm receipt",
    }),
  }));

  await user.click(card.getByRole("button", { name: "Email" }));
  expect(open).toHaveBeenCalledWith("mailto:?subject=Claim%20TEST-42", "_self");

  await user.click(screen.getByRole("button", { name: "Note" }));
  const note = screen.getByLabelText("Activity note");
  await user.type(note, "Manual follow-up");
  await user.click(screen.getByRole("button", { name: "Save Note" }));
  expect(await screen.findByText("Manual follow-up", { selector: "p" })).toBeInTheDocument();
  await waitFor(() => expect(note).toHaveValue(""));
});
