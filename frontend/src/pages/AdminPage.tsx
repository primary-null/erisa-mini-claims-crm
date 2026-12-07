import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { LocalRuntimeChip } from "../components/LocalRuntimeChip";
import { useAuth } from "../context/AuthContext";
import { api, ApiError } from "../lib/api";
import { formatRoleLabel } from "../lib/format";
import {
  isAdmin,
  type DeskLayoutPayload,
  type Horsepower,
  type LlmAlloc,
  type LocalModel,
} from "../types/api";
import { DESK_SURFACE_LABELS, DESK_SURFACES } from "../lib/deskPrefs";
import { LocalModelPicker } from "./SettingsPage";

const PAIRINGS: DeskLayoutPayload[] = DESK_SURFACES.flatMap((left) =>
  DESK_SURFACES.filter((right) => right !== left).map((right) => ({ left, right })),
);

function pairingValue(layout: DeskLayoutPayload | null | undefined): string {
  if (!layout) return "";
  return `${layout.left}|${layout.right}`;
}

const RANK_OPTIONS = [
  { value: "analyst", label: "Claims Analyst" },
  { value: "lead", label: "Lead" },
  { value: "admin", label: "Admin" },
] as const;

const HORSEPOWER_OPTIONS: { value: Horsepower; label: string }[] = [
  { value: "desk", label: "Desk default" },
  { value: "work", label: "Work" },
  { value: "bulk", label: "Bulk" },
  { value: "zdr", label: "ZDR" },
];

const HORSEPOWER_TIERS: Record<Horsepower, ReadonlyArray<LocalModel["tier"]>> = {
  desk: [],
  work: ["compact", "work"],
  bulk: ["compact", "work", "bulk"],
  zdr: ["compact", "work", "bulk"],
};

function slotKey(slot: { provider: string; model: string } | null | undefined): string {
  if (!slot) return "";
  return `${slot.provider}:${slot.model}`;
}

function modelsForHorsepower(
  catalog: LocalModel[],
  horsepower: Horsepower,
  zdrConfigured: boolean,
): LocalModel[] {
  const tiers = HORSEPOWER_TIERS[horsepower];
  return catalog.filter((model) => {
    if (model.source === "zdr") {
      return horsepower === "zdr" && zdrConfigured;
    }
    return tiers.includes(model.tier);
  });
}

function HorsepowerGrant({
  name,
  alloc,
  catalog,
  zdrConfigured,
  disabled,
  onChange,
}: {
  name: string;
  alloc: LlmAlloc | null | undefined;
  catalog: LocalModel[];
  zdrConfigured: boolean;
  disabled: boolean;
  onChange: (alloc: LlmAlloc | null) => void;
}) {
  const horsepower: Horsepower = alloc?.horsepower ?? "desk";
  const allowed = modelsForHorsepower(catalog, horsepower, zdrConfigured);
  const selectClass = "block w-full border border-line bg-canvas px-2 py-1 text-xs text-ink";

  function emit(next: Horsepower, primaryKey: string, secondaryKey: string) {
    if (next === "desk") {
      onChange(null);
      return;
    }
    const pick = (key: string): LlmAlloc["primary"] => {
      if (!key) return null;
      const [provider, ...rest] = key.split(":");
      const model = rest.join(":");
      if ((provider !== "local" && provider !== "zdr") || !model) return null;
      return { provider, model };
    };
    onChange({
      horsepower: next,
      primary: pick(primaryKey),
      secondary: pick(secondaryKey),
    });
  }

  return (
    <div className="flex min-w-[11rem] flex-col gap-1">
      <select
        aria-label={`LLM horsepower for ${name}`}
        value={horsepower}
        disabled={disabled}
        onChange={(event) =>
          emit(event.target.value as Horsepower, slotKey(alloc?.primary), "")
        }
        className={selectClass}
      >
        {HORSEPOWER_OPTIONS.map((option) => (
          <option key={option.value} value={option.value}>
            {option.label}
          </option>
        ))}
      </select>
      {horsepower !== "desk" && (
        <>
          <select
            aria-label={`Primary model for ${name}`}
            value={slotKey(alloc?.primary)}
            disabled={disabled}
            onChange={(event) =>
              emit(horsepower, event.target.value, slotKey(alloc?.secondary))
            }
            className={selectClass}
          >
            <option value="">Inherit desk model</option>
            {allowed.map((model) => (
              <option key={`${model.source}:${model.name}`} value={`${model.source}:${model.name}`}>
                Primary · {model.name}
              </option>
            ))}
          </select>
          <select
            aria-label={`Secondary model for ${name}`}
            value={slotKey(alloc?.secondary)}
            disabled={disabled}
            onChange={(event) =>
              emit(horsepower, slotKey(alloc?.primary), event.target.value)
            }
            className={selectClass}
          >
            <option value="">No second agent</option>
            {allowed.map((model) => (
              <option key={`sec-${model.source}:${model.name}`} value={`${model.source}:${model.name}`}>
                Secondary · {model.name}
              </option>
            ))}
          </select>
        </>
      )}
    </div>
  );
}

export function AdminPage() {
  const { user, refreshSession } = useAuth();
  const queryClient = useQueryClient();
  const overview = useQuery({
    queryKey: ["admin", "overview"],
    queryFn: () => api.getAdminOverview(),
    enabled: isAdmin(user),
    retry: false,
  });

  const patchUser = useMutation({
    mutationFn: ({
      userId,
      role,
      desk_layout,
      llm_alloc,
    }: {
      userId: number;
      role?: string;
      desk_layout?: DeskLayoutPayload | null;
      llm_alloc?: LlmAlloc | null;
    }) => api.patchAdminUser(userId, { role, desk_layout, llm_alloc }),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["admin", "overview"] });
      await refreshSession();
    },
  });

  const upgradePlan = useMutation({
    mutationFn: () => api.upgradeDeskPlan(),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["admin", "overview"] });
      await refreshSession();
    },
  });

  const catalog = useQuery({
    queryKey: ["local", "models"],
    queryFn: () => api.getLocalModels(),
    enabled: isAdmin(user),
    retry: false,
  });

  if (!isAdmin(user)) {
    return (
      <div className="mx-auto max-w-lg border border-line bg-surface px-6 py-10 text-center">
        <p className="kicker">Back office</p>
        <h1 className="mt-2 text-xl font-semibold text-ink">Admin access required</h1>
        <p className="mt-2 text-sm text-muted">
          This portal is for operations staff. Analysts work claims from the desk.
        </p>
        <Link
          to="/work-queue"
          className="mt-6 inline-flex border border-line-strong bg-canvas px-3 py-1.5 text-sm font-medium text-ink-soft hover:bg-lift"
        >
          Open work queue
        </Link>
      </div>
    );
  }

  const error =
    overview.error instanceof ApiError
      ? overview.error.detail
      : overview.isError
        ? "Could not load the admin portal."
        : patchUser.error instanceof ApiError
          ? patchUser.error.detail
          : upgradePlan.error instanceof ApiError
            ? upgradePlan.error.detail
            : null;

  const plan = overview.data?.plan;
  const canUpgrade = Boolean(plan?.can_upgrade);
  const models = catalog.data?.catalog ?? [];
  const zdrConfigured = Boolean(catalog.data?.zdr_configured);

  return (
    <div className="space-y-5">
      <div>
        <p className="kicker">Back office</p>
        <h1 className="text-xl font-semibold tracking-tight text-ink">Admin portal</h1>
        <p className="mt-1 max-w-2xl text-sm text-muted">
          People, ranks, and desk software. This is not the claims queue. Analysts
          never see this screen.
        </p>
      </div>

      <section className="grid gap-px border border-line bg-line sm:grid-cols-4">
        <div className="bg-surface px-4 py-3">
          <div className="kicker">Analysts</div>
          <div className="mt-1 font-mono text-2xl tabular-nums text-ink">
            {overview.data?.analyst_count ?? "—"}
          </div>
        </div>
        <div className="bg-surface px-4 py-3">
          <div className="kicker">Leads</div>
          <div className="mt-1 font-mono text-2xl tabular-nums text-ink">
            {overview.data?.lead_count ?? "—"}
          </div>
        </div>
        <div className="bg-surface px-4 py-3">
          <div className="kicker">Admins</div>
          <div className="mt-1 font-mono text-2xl tabular-nums text-ink">
            {overview.data?.admin_count ?? "—"}
          </div>
        </div>
        <div className="bg-surface px-4 py-3">
          <div className="kicker">Signed in as</div>
          <div className="mt-1 text-sm font-medium text-ink">{user?.name}</div>
          <div className="font-mono text-[11px] text-dim">{user?.email}</div>
        </div>
      </section>

      {error && (
        <p role="alert" className="border border-critical/30 bg-critical-soft px-3 py-2 text-sm text-critical">
          {error}
        </p>
      )}

      <section className="border border-line bg-surface">
        <div className="border-b border-line px-4 py-3">
          <h2 className="text-sm font-semibold text-ink">Software plan</h2>
          <p className="mt-0.5 text-xs text-dim">
            Desk is the local walkthrough. Recovery is the full product shape for
            this demo — no billing, one click.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-3 px-4 py-3">
          <span className="stamp tone-ink">{plan?.label ?? "Desk"}</span>
          {canUpgrade ? (
            <button
              type="button"
              disabled={upgradePlan.isPending}
              onClick={() => upgradePlan.mutate()}
              className="border border-line-strong bg-canvas px-2.5 py-1 text-[12px] font-medium text-ink hover:bg-lift disabled:opacity-60"
            >
              {upgradePlan.isPending ? "Upgrading…" : "Upgrade to Recovery"}
            </button>
          ) : (
            <p className="text-xs text-muted">This desk is already on Recovery.</p>
          )}
        </div>
      </section>

      <section className="border border-line bg-surface">
        <div className="border-b border-line px-4 py-3">
          <h2 className="text-sm font-semibold text-ink">Desk users</h2>
          <p className="mt-0.5 text-xs text-dim">
            Promote a person when they earn more access. Default split pairing is
            a starting workflow; they can still change it in Settings. Horsepower
            is a grant, not a rank: desk default is llama3.2 for everyone until
            you raise it.
          </p>
        </div>
        <div className="overflow-x-auto">
          <table className="min-w-full text-left text-sm">
            <thead className="bg-canvas text-[11px] font-semibold tracking-wide text-dim uppercase">
              <tr>
                <th className="px-4 py-2">Name</th>
                <th className="px-4 py-2">Email</th>
                <th className="px-4 py-2">Rank</th>
                <th className="px-4 py-2">Split default</th>
                <th className="px-4 py-2">LLM horsepower</th>
                <th className="px-4 py-2">Status</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {(overview.data?.users ?? []).map((row) => (
                <tr key={row.id}>
                  <td className="px-4 py-2 font-medium text-ink">{row.name}</td>
                  <td className="px-4 py-2 font-mono text-xs text-muted">{row.email}</td>
                  <td className="px-4 py-2">
                    <select
                      id={`rank-${row.id}`}
                      aria-label={`Rank for ${row.name}`}
                      value={row.role}
                      disabled={patchUser.isPending}
                      onChange={(event) =>
                        patchUser.mutate({ userId: row.id, role: event.target.value })
                      }
                      className="border border-line bg-canvas px-2 py-1 text-xs text-ink"
                    >
                      {RANK_OPTIONS.map((option) => (
                        <option key={option.value} value={option.value}>
                          {option.label}
                        </option>
                      ))}
                      {!RANK_OPTIONS.some((option) => option.value === row.role) && (
                        <option value={row.role}>{formatRoleLabel(row.role)}</option>
                      )}
                    </select>
                  </td>
                  <td className="px-4 py-2">
                    <select
                      aria-label={`Split default for ${row.name}`}
                      value={pairingValue(row.desk_layout)}
                      disabled={patchUser.isPending}
                      onChange={(event) => {
                        const [left, right] = event.target.value.split("|");
                        if (left && right) {
                          patchUser.mutate({
                            userId: row.id,
                            desk_layout: {
                              left: left as DeskLayoutPayload["left"],
                              right: right as DeskLayoutPayload["right"],
                            },
                          });
                        }
                      }}
                      className="border border-line bg-canvas px-2 py-1 text-xs text-ink"
                    >
                      <option value="">Unset</option>
                      {PAIRINGS.map((pair) => (
                        <option
                          key={`${pair.left}|${pair.right}`}
                          value={`${pair.left}|${pair.right}`}
                        >
                          {DESK_SURFACE_LABELS[pair.left]} | {DESK_SURFACE_LABELS[pair.right]}
                        </option>
                      ))}
                    </select>
                  </td>
                  <td className="px-4 py-2">
                    <HorsepowerGrant
                      name={row.name}
                      alloc={row.llm_alloc}
                      catalog={models}
                      zdrConfigured={zdrConfigured}
                      disabled={patchUser.isPending}
                      onChange={(llm_alloc) =>
                        patchUser.mutate({ userId: row.id, llm_alloc })
                      }
                    />
                  </td>
                  <td className="px-4 py-2 text-muted">
                    {row.is_active ? "Active" : "Inactive"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section className="border border-line bg-surface">
        <div className="border-b border-line px-4 py-3">
          <h2 className="text-sm font-semibold text-ink">Local AI</h2>
        </div>
        <div className="px-4 py-3">
          <LocalRuntimeChip manualWarmup />
          <LocalModelPicker />
        </div>
      </section>
    </div>
  );
}
