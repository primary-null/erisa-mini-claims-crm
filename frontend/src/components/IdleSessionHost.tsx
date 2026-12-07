import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { useAuth } from "../context/AuthContext";
import {
  IDLE_ACTIVITY_EVENTS,
  IDLE_AT_KEY,
  IDLE_CHANNEL,
  IDLE_TIMING,
  idlePhaseAt,
  readIdlePace,
  warnRemainingMs,
  writeLastActivity,
} from "../lib/idleSession";
import { IdleTimeoutModal } from "./IdleTimeoutModal";

export function IdleSessionHost() {
  const { user, logout } = useAuth();
  const [pace, setPace] = useState(readIdlePace);
  const [now, setNow] = useState(() => Date.now());
  const lastRef = useRef(Date.now());
  const warning = useRef(false);
  const signingOut = useRef(false);
  const channelRef = useRef<BroadcastChannel | null>(null);

  const bump = useCallback((at = Date.now()) => {
    lastRef.current = at;
    writeLastActivity(at);
    try {
      channelRef.current?.postMessage({ at });
    } catch {
      /* closed channel */
    }
  }, []);

  useLayoutEffect(() => {
    if (!user) return;
    bump(Date.now());
  }, [user, bump]);

  useEffect(() => {
    if (!user) return undefined;
    const onPrefs = () => setPace(readIdlePace());
    window.addEventListener("erisa-idle-pace", onPrefs);
    return () => window.removeEventListener("erisa-idle-pace", onPrefs);
  }, [user]);

  useEffect(() => {
    if (!user) return undefined;
    const onActivity = () => {
      if (warning.current) return;
      bump();
    };
    for (const name of IDLE_ACTIVITY_EVENTS) {
      window.addEventListener(name, onActivity, { passive: true });
    }
    const onStorage = (event: StorageEvent) => {
      if (event.key !== IDLE_AT_KEY || !event.newValue) return;
      const at = Number(event.newValue);
      if (Number.isFinite(at) && at > lastRef.current) lastRef.current = at;
    };
    window.addEventListener("storage", onStorage);
    try {
      const channel = new BroadcastChannel(IDLE_CHANNEL);
      channelRef.current = channel;
      channel.onmessage = (event: MessageEvent<{ at?: number }>) => {
        const at = event.data?.at;
        if (typeof at === "number" && at > lastRef.current) lastRef.current = at;
      };
    } catch {
      channelRef.current = null;
    }
    return () => {
      for (const name of IDLE_ACTIVITY_EVENTS) {
        window.removeEventListener(name, onActivity);
      }
      window.removeEventListener("storage", onStorage);
      channelRef.current?.close();
      channelRef.current = null;
    };
  }, [user, bump]);

  useEffect(() => {
    if (!user) return undefined;
    const id = window.setInterval(() => setNow(Date.now()), 250);
    return () => window.clearInterval(id);
  }, [user]);

  const timing = IDLE_TIMING[pace];
  const phase = user ? idlePhaseAt(lastRef.current, now, timing) : "ok";
  warning.current = phase === "warn";

  useEffect(() => {
    if (phase !== "out" || !user || signingOut.current) return;
    signingOut.current = true;
    void logout().finally(() => {
      signingOut.current = false;
    });
  }, [phase, user, logout]);

  if (!user) return null;

  return (
    <IdleTimeoutModal
      open={phase === "warn"}
      remainingMs={warnRemainingMs(lastRef.current, now, timing)}
      idleLabel={timing.label}
      onStay={() => {
        warning.current = false;
        bump();
        setNow(Date.now());
      }}
      onSignOut={() => {
        void logout();
      }}
    />
  );
}
