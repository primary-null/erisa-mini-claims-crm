import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ApiError } from "../lib/api";
import { DEMO_PAYER_E164 } from "../lib/demoPayerE164";
import { HelpTip } from "./HelpTip";

interface ReachPayerProps {
  claimId: string;
  claimNumber: string;
  payerName: string | null;
  "data-tour"?: string;
}

const fieldClass =
  "mt-1 block w-full border border-line bg-surface px-3 py-2 text-sm text-ink placeholder:text-dim focus-visible:outline-2 focus-visible:outline-accent";
const actionClass =
  "border border-line bg-surface px-4 py-2 text-sm font-semibold text-ink hover:border-accent disabled:opacity-50";

export function ReachPayer({
  claimId,
  claimNumber,
  payerName,
  "data-tour": tourId,
}: ReachPayerProps) {
  const queryClient = useQueryClient();
  const payer = payerName ?? "Unknown Payer";
  const [number, setNumber] = useState(() =>
    Object.hasOwn(DEMO_PAYER_E164, payer) ? DEMO_PAYER_E164[payer] ?? "" : "",
  );
  const [desk, setDesk] = useState("");
  const [body, setBody] = useState("");
  const to = number.trim();

  const commsKey = ["claim-comms", claimId];
  const commsQuery = useQuery({
    queryKey: commsKey,
    queryFn: () => api.listComms(claimId),
  });
  const lastEvent = commsQuery.data?.[0];

  const outbound = useMutation({
    mutationFn: async (channel: "call" | "sms") => {
      // Accept the same common US phone formatting as the API.
      const compact = to.replace(/[\s().-]/g, "");
      const destination = /^\d{10}$/.test(compact)
        ? `+1${compact}`
        : /^1\d{10}$/.test(compact)
          ? `+${compact}`
          : compact;
      const payload = { to_e164: to, from_e164: desk.trim() || undefined };
      const result =
        channel === "call"
          ? await api.callPayer(claimId, payload)
          : await api.textPayer(claimId, { ...payload, body: body.trim() });
      return { channel, destination, provider: result.provider, body: body.trim() };
    },
    onSuccess: ({ channel, destination, provider, body: smsBody }) => {
      void queryClient.invalidateQueries({ queryKey: ["claim", claimId] });
      const stubHandoff = !provider || provider === "stub";
      if (stubHandoff && /^\+[0-9]+$/.test(destination)) {
        if (channel === "call") {
          window.open(`tel:${destination}`, "_self");
        } else {
          const withBody = smsBody
            ? `sms:${destination}?body=${encodeURIComponent(smsBody)}`
            : `sms:${destination}`;
          window.open(withBody, "_self");
        }
      }
    },
    onSettled: () => queryClient.invalidateQueries({ queryKey: commsKey }),
  });

  const outboundError = outbound.error;
  const historyError = commsQuery.error;

  return (
    <section
      aria-labelledby="reach-payer-heading"
      data-tour={tourId}
      className="border border-line bg-surface p-5"
    >
      <div className="flex items-center gap-1.5">
        <h2 id="reach-payer-heading" className="text-base font-semibold text-ink">
          Reach payer
        </h2>
        <HelpTip topic="claim.reach" />
      </div>
      <div className="mt-4 grid gap-3 sm:grid-cols-2">
        <label className="text-sm font-medium text-ink">
          Payer phone number
          <input
            type="tel"
            placeholder="+15551210001"
            value={number}
            onChange={(event) => setNumber(event.target.value)}
            className={fieldClass}
          />
        </label>
        <label className="text-sm font-medium text-ink">
          Your phone number (optional)
          <input
            type="tel"
            value={desk}
            onChange={(event) => setDesk(event.target.value)}
            className={fieldClass}
          />
        </label>
        <label className="text-sm font-medium text-ink sm:col-span-2">
          Text message
          <textarea
            value={body}
            onChange={(event) => setBody(event.target.value)}
            maxLength={1600}
            rows={2}
            className={fieldClass}
          />
        </label>
      </div>
      <div className="mt-4 flex flex-wrap items-center gap-2">
        <button
          type="button"
          onClick={() => outbound.mutate("call")}
          disabled={!to || outbound.isPending}
          className="bg-accent px-4 py-2 text-sm font-semibold text-on-accent disabled:opacity-50"
        >
          Call
        </button>
        <button
          type="button"
          onClick={() => outbound.mutate("sms")}
          disabled={!to || !body.trim() || outbound.isPending}
          className={actionClass}
        >
          Text
        </button>
        <button
          type="button"
          onClick={() => {
            const subject = encodeURIComponent(`Claim ${claimNumber}`);
            void api
              .createActivity(claimId, {
                type: "Email",
                note: `Email draft opened for ${payer} (claim ${claimNumber})`,
              })
              .then(() => {
                void queryClient.invalidateQueries({ queryKey: ["claim", claimId] });
                void queryClient.invalidateQueries({ queryKey: commsKey });
              })
              .catch(() => {
                /* mailbox still opens */
              });
            window.open(`mailto:?subject=${subject}`, "_self");
          }}
          className={actionClass}
        >
          Email
        </button>
        {!to && <span className="text-sm text-dim">Enter a phone number</span>}
      </div>
      {lastEvent && (
        <p role="status" className="mt-3 text-sm text-dim">
          Last contact: {lastEvent.channel} · {lastEvent.status}
        </p>
      )}
      {outboundError && (
        <p role="alert" className="mt-3 text-sm text-critical">
          {outboundError instanceof ApiError ? outboundError.detail : "Could not reach payer."}
        </p>
      )}
      {historyError && (
        <p role="alert" className="mt-3 text-sm text-critical">
          {historyError instanceof ApiError ? historyError.detail : "Could not load communication status."}
        </p>
      )}
    </section>
  );
}
