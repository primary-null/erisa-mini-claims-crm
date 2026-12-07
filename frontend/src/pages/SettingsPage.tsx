import { useId, useRef, useState } from "react";
import { Cloud, Cpu, Gpu } from "lucide-react";
import { LocalRuntimeChip } from "../components/LocalRuntimeChip";
import { useAuth } from "../context/AuthContext";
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
  ["work", "Work"],
  ["bulk", "Bulk"],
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
          ? "Model catalog is not on this API yet"
          : "Could not load the model catalog."}
      </p>
    );
  }
  if (!models.data) return <p className="mt-3 text-sm text-muted">Loading model catalog…</p>;

  const { provider, selected_model: current, catalog, zdr_configured: hosted } = models.data;
  const selectedTier = catalog.find(
    (model) => model.name === current && model.source === provider,
  )?.tier;
  const localModels = catalog.filter((model) => model.source === "local");
  const hostedModels = catalog.filter((model) => model.source === "zdr");

  function renderModel(model: LocalModel) {
    const modelProvider = model.source;
    const Icon = MODEL_ICONS[model.icon_hint];
    return (
      <label key={model.name} className="flex items-start gap-2 py-1 text-sm text-ink">
        <input
          type="radio"
          name={radioName}
          className="mt-1 accent-accent"
          checked={provider === modelProvider && current === model.name}
          onChange={() => select.mutate({ provider: modelProvider, model: model.name })}
        />
        <Icon aria-hidden="true" strokeWidth={1.75} className="mt-0.5 h-4 w-4 shrink-0 text-muted" />
        <span className="min-w-0 break-words">
          {model.name}
          {model.parameter_size && <span className="ml-2 text-xs text-muted">{model.parameter_size}</span>}
          {modelProvider === "local" && model.fits_vram_hint === false && (
            <span className="block text-xs text-warn">May exceed this GPU’s VRAM.</span>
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
        {provider === "zdr" && <span className="ml-2 text-muted">Hosted ZDR</span>}
      </p>
      {user?.llm_alloc ? (
        <p className="text-xs text-muted">
          Your grant is {user.llm_alloc.horsepower}. Claim summaries use your
          primary; the dashboard uses a secondary agent when one is set. Rank
          does not raise this automatically.
        </p>
      ) : (
        <p className="text-xs text-muted">
          You are on the desk default. Extra horsepower is an admin grant.
        </p>
      )}
      {admin ? (
        <fieldset disabled={select.isPending} className="space-y-3 border-t border-line pt-2">
          <legend className="pr-2 text-xs font-medium text-muted">Summary model</legend>
          {MODEL_TIERS.map(([tier, label]) => {
            const group = localModels.filter((model) => model.tier === tier);
            if (!group.length) return null;
            return (
              <div key={tier} role="group" aria-label={label}>
                <p className="stamp tone-muted">{label}</p>
                {group.map(renderModel)}
              </div>
            );
          })}
          {localModels.length === 0 && <p className="text-muted">No local models in the catalog.</p>}
          {hosted && (
            <div role="group" aria-label="Hosted ZDR">
              <p className="stamp tone-muted">Hosted ZDR</p>
              {hostedModels.length ? hostedModels.map(renderModel) : (
                <p className="text-muted">The catalog did not return a hosted model.</p>
              )}
            </div>
          )}
        </fieldset>
      ) : <p className="text-muted">Ask an admin to change models.</p>}
      {!hosted && <p className="text-muted">Hosted ZDR is unconfigured.</p>}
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
        Gray uses cool graphite paper. Dark is the night desk. Your choice is saved in this browser.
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
        setNote("Pairing is saved in this browser until the API stores it per user.");
        return;
      }
      setNote(err instanceof ApiError ? err.detail : "Could not save the pairing.");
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
        Desk layout
      </h2>
      <p className="mt-2 max-w-prose text-[13px] leading-snug text-muted">
        Split puts two desk surfaces side by side. Choose your own pairing. An
        admin can also set a default pairing for you.
      </p>
      <label className="mt-3 flex items-start gap-2 text-[13px] text-ink">
        <input
          type="checkbox"
          className="mt-0.5"
          checked={splitOn}
          onChange={(event) => onSplit(event.target.checked)}
        />
        <span>Use split view on Queue, Dashboard, and Import</span>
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
        In-app toasts are always on. They stay at the corner of the desk for a few
        seconds and do not include claim details.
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
        After a quiet period the desk asks if you are still here, then signs out.
        Signing back in returns you to the last queue, dashboard, or claim. This
        browser does not keep notes or patient names for that restore.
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
            {id === "work" ? "30 minutes" : "1 minute test"}
          </button>
        ))}
      </div>
      <p className="mt-2 text-[12px] text-dim">
        Warning countdown is {IDLE_TIMING[pace].warnMs / 1000}s after{" "}
        {IDLE_TIMING[pace].label.replace(" (desk test)", "")} of no pointer, key,
        or touch activity.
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
        Software
      </h2>
      <p className="mt-2 max-w-prose text-[13px] leading-snug text-muted">
        Desk is the walkthrough. Recovery is the full product shape for this
        demo. There is no payment step.
      </p>
      {operations ? (
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <button
            type="button"
            className="border border-line-strong bg-canvas px-2.5 py-1 text-[12px] font-medium text-ink hover:bg-lift disabled:opacity-60"
            disabled={upgrade.isPending}
            onClick={() => upgrade.mutate()}
          >
            {upgrade.isPending ? "Upgrading…" : "Upgrade to Recovery"}
          </button>
          {upgrade.isSuccess ? (
            <span className="stamp tone-ok">Recovery</span>
          ) : null}
          {upgrade.error instanceof ApiError ? (
            <p className="text-[12px] text-warn">{upgrade.error.detail}</p>
          ) : null}
        </div>
      ) : (
        <p className="mt-3 text-[13px] text-muted">
          Ask an admin if you need Recovery features or a higher rank.
        </p>
      )}
    </section>
  );
}

export function SettingsPage() {
  const { user } = useAuth();
  const operations = isAdmin(user);

  return (
    <div className="mx-auto max-w-xl space-y-4">
      <header>
        <p className="kicker">Desk</p>
        <h1 className="mt-1 text-lg font-semibold tracking-tight text-ink">Settings</h1>
      </header>
      <AppearanceSection />
      <DeskLayoutSection />
      <NotificationsSection />
      <SessionSection />
      <PlanSection />
      <section aria-labelledby="settings-local-ai" className="border-t border-line pt-4">
        <h2 id="settings-local-ai" className="stamp mark-hairline tone-muted">
          Local AI
        </h2>
        <div className="mt-3">
          <LocalRuntimeChip manualWarmup={operations} />
          <LocalModelPicker />
        </div>
      </section>
    </div>
  );
}
