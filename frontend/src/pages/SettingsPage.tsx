import { useId, useRef, useState } from "react";
import { Cloud, Cpu, Gpu } from "lucide-react";
import { LocalRuntimeChip } from "../components/LocalRuntimeChip";
import { HelpTip } from "../components/HelpTip";
import { useAuth } from "../context/AuthContext";
import { useGuide } from "../context/GuideContext";
import { useLocalNotify } from "../context/LocalNotifyContext";
import { useTheme, type Theme } from "../context/ThemeContext";
import {
  DESK_SURFACE_LABELS,
  DESK_SURFACES,
  desktopAlertsEnabled,
  parseDeskLayout,
  resolveDeskLayout,
  setDeskLayout,
  setDesktopAlerts,
  setSplitDeskEnabled,
  splitDeskEnabled,
  type DeskSurface,
} from "../lib/deskPrefs";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ApiError } from "../lib/api";
import { IDLE_TIMING, readIdlePace, writeIdlePace, type IdlePace } from "../lib/idleSession";
import { isAdmin, type LocalModel } from "../types/api";

const MODEL_TIERS = [
  ["compact", "Compact"],
  ["work", "Standard"],
  ["bulk", "Large"],
  [null, "Available models"],
] as const;

const MODEL_ICONS = { cpu: Cpu, gpu: Gpu, cloud: Cloud };
const LOCAL_MODELS_KEY = ["local", "models"] as const;

export function LocalModelPicker() {
  const { user } = useAuth();
  const admin = isAdmin(user);
  const radioName = useId();
  const queryClient = useQueryClient();
  const models = useQuery({
    queryKey: LOCAL_MODELS_KEY,
    queryFn: () => api.getLocalModels(),
    enabled: Boolean(user),
    retry: false,
  });
  const select = useMutation({
    mutationFn: api.selectLocalModel,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: LOCAL_MODELS_KEY }),
  });

  if (models.isError) {
    return (
      <p role="status" className="mt-3 text-sm text-muted">
        {models.error instanceof ApiError && models.error.status === 404
          ? "AI model list is not available yet."
          : "Could not load AI models."}
      </p>
    );
  }
  if (!models.data) return <p className="mt-3 text-sm text-muted">Loading AI models…</p>;

  const { provider, selected_model: current, catalog, zdr_configured: hosted } = models.data;
  const selectedTier = catalog.find(
    (model) => model.name === current && model.source === provider,
  )?.tier;
  const localModels = catalog.filter((model) => model.source === "local");
  const hostedModels = catalog.filter((model) => model.source === "zdr");

  function renderModel(model: LocalModel) {
    const modelProvider = model.source;
    // Local models without hardware metadata (non-Ollama servers) show no icon.
    const Icon =
      model.source === "local" && model.tier === null ? null : MODEL_ICONS[model.icon_hint];
    return (
      <label key={model.name} className="flex items-start gap-2 py-1 text-sm text-ink">
        <input
          type="radio"
          name={radioName}
          className="mt-1 accent-accent"
          checked={provider === modelProvider && current === model.name}
          onChange={() => select.mutate({ provider: modelProvider, model: model.name })}
        />
        {Icon ? (
          <Icon aria-hidden="true" strokeWidth={1.75} className="mt-0.5 h-4 w-4 shrink-0 text-muted" />
        ) : (
          <span aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0" />
        )}
        <span className="min-w-0 break-words">
          {model.name}
          {model.parameter_size && <span className="ml-2 text-xs text-muted">{model.parameter_size}</span>}
          {modelProvider === "local" && model.tier !== null && model.fits_vram_hint === false && (
            <span className="block text-xs text-warn">May exceed this server’s GPU memory.</span>
          )}
        </span>
      </label>
    );
  }

  return (
    <div className="mt-4 space-y-2 text-sm">
      <p className="text-ink">
        <span className="text-muted">Current model </span>
        <strong>{current || "Unavailable"}</strong>
        {selectedTier && <span className="ml-2 text-muted">{MODEL_TIERS.find(([tier]) => tier === selectedTier)?.[1]}</span>}
        {provider === "zdr" && <span className="ml-2 text-muted">Hosted AI</span>}
      </p>
      {user?.llm_alloc ? (
        <p className="text-xs text-muted">
          Claim summaries and the dashboard brief use the AI model your admin
          assigned to you.
        </p>
      ) : (
        <p className="text-xs text-muted">
          You are using the default AI model. Ask an admin if you need a
          different model.
        </p>
      )}
      {admin ? (
        <fieldset disabled={select.isPending} className="space-y-3 border-t border-line pt-2">
          <legend className="pr-2 text-xs font-medium text-muted">Summary model</legend>
          {MODEL_TIERS.map(([tier, label]) => {
            const group = localModels.filter((model) => model.tier === tier);
            if (!group.length) return null;
            return (
              <div key={label} role="group" aria-label={label}>
                <p className="stamp tone-muted">{label}</p>
                {group.map(renderModel)}
              </div>
            );
          })}
          {localModels.length === 0 && <p className="text-muted">No local AI models are available.</p>}
          {hosted && (
            <div role="group" aria-label="Hosted AI">
              <p className="stamp tone-muted">Hosted AI</p>
              {hostedModels.length ? hostedModels.map(renderModel) : (
                <p className="text-muted">No hosted AI models are available.</p>
              )}
            </div>
          )}
        </fieldset>
      ) : <p className="text-muted">Ask an admin to change models.</p>}
      {!hosted && <p className="text-muted">Hosted AI is not set up.</p>}
      {select.isPending && <p role="status" className="text-muted">Changing model…</p>}
      {select.isError && (
        <p role="alert" className="text-critical">
          {select.error instanceof ApiError ? select.error.detail : "Could not change the model."}
        </p>
      )}
    </div>
  );
}

function permissionNote(permission: string): string | null {
  if (permission === "denied") {
    return "Desktop notifications are blocked in this browser.";
  }
  if (permission === "unsupported") {
    return "Desktop notifications are unavailable in this browser.";
  }
  return null;
}

const THEME_OPTIONS: { id: Theme; label: string }[] = [
  { id: "light", label: "Light" },
  { id: "gray", label: "Gray" },
  { id: "dark", label: "Dark" },
];

function AppearanceSection() {
  const { theme, setTheme } = useTheme();

  return (
    <section aria-labelledby="settings-appearance" className="border-t border-line pt-4">
      <h2 id="settings-appearance" className="stamp mark-hairline tone-muted">
        Appearance
      </h2>
      <p className="mt-2 text-[13px] text-muted">
        Choose a light, gray, or dark theme. Your choice is saved in this browser.
      </p>
      <div className="mt-3 flex flex-wrap gap-2">
        {THEME_OPTIONS.map((option) => (
          <button
            key={option.id}
            type="button"
            aria-pressed={theme === option.id}
            onClick={() => setTheme(option.id)}
            className={[
              "border px-2.5 py-1 text-[12px] font-medium",
              theme === option.id
                ? "border-line-strong bg-lift text-ink"
                : "border-line bg-canvas text-muted hover:text-ink",
            ].join(" ")}
          >
            {option.label}
          </button>
        ))}
      </div>
    </section>
  );
}

function DeskLayoutSection() {
  const { user, refreshSession } = useAuth();
  const seed = parseDeskLayout(user?.desk_layout);
  const [splitOn, setSplitOn] = useState(() => splitDeskEnabled());
  const [layout, setLayoutState] = useState(() => resolveDeskLayout(seed));
  const [note, setNote] = useState<string | null>(null);

  async function persist(next: { left: DeskSurface; right: DeskSurface }) {
    setDeskLayout(next);
    window.dispatchEvent(new Event("erisa-desk-prefs"));
    try {
      await api.patchMe({ desk_layout: next });
      await refreshSession();
      setNote(null);
    } catch (err) {
      if (err instanceof ApiError && (err.status === 404 || err.status === 405)) {
        setNote("Split view layout is saved in this browser.");
        return;
      }
      setNote(err instanceof ApiError ? err.detail : "Could not save the layout.");
    }
  }

  function changeSide(side: "left" | "right", value: DeskSurface) {
    const next =
      side === "left"
        ? { left: value, right: layout.right === value ? layout.left : layout.right }
        : { left: layout.left === value ? layout.right : layout.left, right: value };
    setLayoutState(next);
    void persist(next);
  }

  function onSplit(next: boolean) {
    setSplitOn(next);
    setSplitDeskEnabled(next);
    window.dispatchEvent(new Event("erisa-desk-prefs"));
  }

  return (
    <section aria-labelledby="settings-layout" className="border-t border-line pt-4">
      <h2 id="settings-layout" className="stamp mark-hairline tone-muted">
        Split view
      </h2>
      <p className="mt-2 max-w-prose text-[13px] leading-snug text-muted">
        Show two pages side by side. Choose which pages appear on the left and
        right, or use the default set by your admin.
      </p>
      <label className="mt-3 flex items-start gap-2 text-[13px] text-ink">
        <input
          type="checkbox"
          className="mt-0.5"
          checked={splitOn}
          onChange={(event) => onSplit(event.target.checked)}
        />
        <span>Use split view on Work Queue, Dashboard, and Import</span>
      </label>
      <div className="mt-3 grid gap-3 sm:grid-cols-2">
        {(["left", "right"] as const).map((side) => (
          <label key={side} className="block text-[12px] text-muted">
            {side === "left" ? "Left" : "Right"}
            <select
              className="mt-1 block w-full border border-line bg-canvas px-2 py-1.5 text-[13px] text-ink"
              value={layout[side]}
              aria-label={`${side === "left" ? "Left" : "Right"} pane`}
              onChange={(event) =>
                changeSide(side, event.target.value as DeskSurface)
              }
            >
              {DESK_SURFACES.map((surface) => (
                <option key={surface} value={surface}>
                  {DESK_SURFACE_LABELS[surface]}
                </option>
              ))}
            </select>
          </label>
        ))}
      </div>
      {note ? <p className="mt-2 text-[12px] text-warn">{note}</p> : null}
    </section>
  );
}

function NotificationsSection() {
  const { notificationPermission, requestDeskAlerts } = useLocalNotify();
  const [desktopAlerts, setDesktopAlertsState] = useState(() => desktopAlertsEnabled());
  const [note, setNote] = useState<string | null>(null);
  const requestingRef = useRef(false);
  const blocked =
    notificationPermission === "denied" || notificationPermission === "unsupported";
  const shown = note ?? permissionNote(notificationPermission);
  const checked = desktopAlerts && notificationPermission === "granted";

  async function onToggle(next: boolean) {
    if (!next) {
      setDesktopAlerts(false);
      setDesktopAlertsState(false);
      setNote(null);
      return;
    }
    if (blocked) {
      setDesktopAlerts(false);
      setDesktopAlertsState(false);
      setNote(permissionNote(notificationPermission));
      return;
    }
    if (requestingRef.current) {
      return;
    }
    requestingRef.current = true;
    try {
      const result = await requestDeskAlerts();
      if (result === "granted") {
        setDesktopAlerts(true);
        setDesktopAlertsState(true);
        setNote(null);
        return;
      }
      setDesktopAlerts(false);
      setDesktopAlertsState(false);
      setNote(
        result === "denied"
          ? "Desktop notifications are blocked in this browser."
          : result === "unsupported"
            ? "Desktop notifications are unavailable in this browser."
            : "Desktop notifications were not enabled.",
      );
    } finally {
      requestingRef.current = false;
    }
  }

  return (
    <section aria-labelledby="settings-notifications" className="border-t border-line pt-4">
      <h2 id="settings-notifications" className="stamp mark-hairline tone-muted">
        Notifications
      </h2>
      <p className="mt-2 max-w-prose text-[13px] leading-snug text-muted">
        In-app alerts are always on. They appear briefly in the corner and never
        include claim details.
      </p>
      <label className="mt-3 flex items-start gap-2 text-[13px] text-ink">
        <input
          type="checkbox"
          className="mt-0.5"
          checked={checked}
          onChange={(event) => void onToggle(event.target.checked)}
        />
        <span>Desktop browser notifications</span>
      </label>
      {shown ? <p className="mt-2 text-[12px] text-warn">{shown}</p> : null}
    </section>
  );
}

function SessionSection() {
  const [pace, setPace] = useState<IdlePace>(() => readIdlePace());

  function choose(next: IdlePace) {
    writeIdlePace(next);
    setPace(next);
    window.dispatchEvent(new Event("erisa-idle-pace"));
  }

  return (
    <section aria-labelledby="settings-session" className="border-t border-line pt-4">
      <h2 id="settings-session" className="stamp mark-hairline tone-muted">
        Session
      </h2>
      <p className="mt-2 max-w-prose text-[13px] leading-snug text-muted">
        After a period of inactivity, you will be asked if you are still here
        before being signed out. Signing back in returns you to your last page
        without saving notes or patient names in this browser.
      </p>
      <div className="mt-3 flex flex-wrap gap-2">
        {(["work", "test"] as const).map((id) => (
          <button
            key={id}
            type="button"
            aria-pressed={pace === id}
            onClick={() => choose(id)}
            className={[
              "border px-2.5 py-1 text-[12px] font-medium",
              pace === id
                ? "border-line-strong bg-lift text-ink"
                : "border-line bg-canvas text-muted hover:text-ink",
            ].join(" ")}
          >
            {id === "work" ? "30 minutes" : "1 minute (test)"}
          </button>
        ))}
      </div>
      <p className="mt-2 text-[12px] text-dim">
        You get a {IDLE_TIMING[pace].warnMs / 1000}-second warning after{" "}
        {IDLE_TIMING[pace].label.replace(" (test)", "")} of inactivity.
      </p>
    </section>
  );
}

function PlanSection() {
  const { user, refreshSession } = useAuth();
  const operations = isAdmin(user);
  const upgrade = useMutation({
    mutationFn: () => api.upgradeDeskPlan(),
    onSuccess: async () => {
      await refreshSession();
    },
  });

  return (
    <section aria-labelledby="settings-plan" className="border-t border-line pt-4">
      <h2 id="settings-plan" className="stamp mark-hairline tone-muted">
        Demo mode
      </h2>
      <p className="mt-2 max-w-prose text-[13px] leading-snug text-muted">
        Standard mode includes the core claims workflow. Full demo mode unlocks
        all features with no payment required.
      </p>
      {operations ? (
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <button
            type="button"
            className="border border-line-strong bg-canvas px-2.5 py-1 text-[12px] font-medium text-ink hover:bg-lift disabled:opacity-60"
            disabled={upgrade.isPending}
            onClick={() => upgrade.mutate()}
          >
            {upgrade.isPending ? "Enabling…" : "Enable full demo mode"}
          </button>
          {upgrade.isSuccess ? (
            <span className="stamp tone-ok">Full demo enabled</span>
          ) : null}
          {upgrade.error instanceof ApiError ? (
            <p className="text-[12px] text-warn">{upgrade.error.detail}</p>
          ) : null}
        </div>
      ) : (
        <p className="mt-3 text-[13px] text-muted">
          Ask an admin if you need additional features or role permissions.
        </p>
      )}
    </section>
  );
}

function GuideSection() {
  const guide = useGuide();
  const [note, setNote] = useState<string | null>(null);
  if (!guide) return null;

  return (
    <section aria-labelledby="settings-guide" className="border-t border-line pt-4">
      <h2 id="settings-guide" className="stamp mark-hairline tone-muted">
        Tour &amp; tips
      </h2>
      <p className="mt-2 max-w-prose text-[13px] leading-snug text-muted">
        Replay the walkthrough, or bring back the tip that opens the first time
        you visit each page.
      </p>
      <div className="mt-3 flex flex-wrap items-center gap-2">
        <button
          type="button"
          className="border border-line-strong bg-canvas px-2.5 py-1 text-[12px] font-medium text-ink hover:bg-lift"
          onClick={guide.startTour}
        >
          {guide.guide?.tour === "done" ? "Replay the tour" : "Take the tour"}
        </button>
        <button
          type="button"
          className="border border-line-strong bg-canvas px-2.5 py-1 text-[12px] font-medium text-ink hover:bg-lift disabled:opacity-60"
          disabled={!guide.guide?.seen.length}
          onClick={() => {
            guide.resetTips();
            setNote("First-visit tips are back on.");
          }}
        >
          Show first-visit tips again
        </button>
        {note ? (
          <span role="status" className="stamp tone-ok">
            {note}
          </span>
        ) : null}
      </div>
    </section>
  );
}

export function SettingsPage() {
  const { user } = useAuth();
  const operations = isAdmin(user);

  return (
    <div className="mx-auto max-w-xl space-y-4">
      <header className="page-head tone-muted">
        <p className="kicker">Account</p>
        <div className="mt-1 flex items-center gap-1.5">
          <h1 className="text-lg font-semibold tracking-tight text-ink">Settings</h1>
          <HelpTip topic="settings.desk" />
        </div>
      </header>
      <AppearanceSection />
      <DeskLayoutSection />
      <NotificationsSection />
      <SessionSection />
      <GuideSection />
      <PlanSection />
      <section aria-labelledby="settings-local-ai" className="border-t border-line pt-4">
        <h2 id="settings-local-ai" className="stamp mark-hairline tone-muted">
          AI settings
        </h2>
        <div className="mt-3">
          <LocalRuntimeChip manualWarmup={operations} />
          <LocalModelPicker />
        </div>
      </section>
    </div>
  );
}
