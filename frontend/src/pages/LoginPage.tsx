import { useState, type FormEvent } from "react";
import { Navigate, useLocation, useNavigate } from "react-router-dom";
import { AlertCircle, Loader2, Lock, Mail, Stamp } from "lucide-react";
import { useAuth } from "../context/AuthContext";
import { ApiError } from "../lib/api";
import { ThemeToggle } from "../components/ThemeToggle";
import { destinationAfterAuth } from "../lib/sessionPlace";

const DEMO_USERS = [
  {
    name: "K. Nguyen",
    role: "Claims Analyst",
    email: "k.nguyen@erisarecovery.com",
    password: "AnalystDemo!1",
  },
  {
    name: "M. Chen",
    role: "Claims Analyst",
    email: "m.chen@erisarecovery.com",
    password: "AnalystDemo!1",
  },
  {
    name: "System Admin",
    role: "Admin",
    email: "admin@erisarecovery.com",
    password: "AdminDemo!1",
  },
] as const;

export function LoginPage() {
  const { user, isLoading, login, serverError } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [demoEmail, setDemoEmail] = useState<string | null>(null);

  const from =
    (location.state as { from?: string } | null)?.from ?? "/work-queue";

  if (!isLoading && user) {
    return <Navigate to={destinationAfterAuth({ user, from })} replace />;
  }

  function afterAuth(signedIn: { id?: number | string; email?: string; role?: string }) {
    navigate(destinationAfterAuth({ user: signedIn, from }), { replace: true });
  }

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    if (!email.trim() || !password) {
      setError("Enter both your work email and password to sign in.");
      return;
    }

    setSubmitting(true);
    try {
      const signedIn = await login(email.trim(), password);
      afterAuth(signedIn);
    } catch (err) {
      if (err instanceof ApiError) {
        setError(err.detail);
      } else {
        setError("Unable to sign in right now. Please try again.");
      }
    } finally {
      setSubmitting(false);
    }
  }

  async function signInDemo(demoEmailValue: string, demoPassword: string) {
    setError(null);
    setDemoEmail(demoEmailValue);
    setSubmitting(true);
    try {
      const signedIn = await login(demoEmailValue, demoPassword);
      afterAuth(signedIn);
    } catch (err) {
      if (err instanceof ApiError) {
        setError(err.detail);
      } else {
        setError("Unable to sign in to that demo account.");
      }
    } finally {
      setSubmitting(false);
      setDemoEmail(null);
    }
  }

  return (
    <div className="login-stage">
      <aside className="login-brand">
        <div className="flex h-9 w-9 items-center justify-center border border-line text-accent">
          <Stamp aria-hidden="true" strokeWidth={1.75} className="h-4 w-4" />
        </div>
        <span aria-hidden="true" className="mt-8 block h-0.5 w-10 bg-accent" />
        <p className="kicker mt-4">ERISA Recovery</p>
        <h1 className="mt-2 max-w-sm text-[2.75rem] leading-tight font-semibold tracking-tight text-ink">
          Hospital claims recovery
        </h1>
        <p className="mt-4 max-w-sm text-sm leading-relaxed text-muted">
          Review denied claims, track appeals, and verify payments.
        </p>
      </aside>

      <main className="login-panel">
        <div className="mb-8 flex items-start justify-between gap-3">
          <h2 className="text-lg font-semibold text-ink">Sign in</h2>
          <ThemeToggle />
        </div>

        {(error || serverError) && (
          <div
            role="alert"
            className="mb-5 flex items-start gap-2.5 border border-critical/30 bg-critical-soft px-3.5 py-3 text-sm text-critical"
          >
            <AlertCircle aria-hidden="true" strokeWidth={1.75} className="mt-0.5 h-4 w-4 shrink-0" />
            <span>{error ?? serverError}</span>
          </div>
        )}

        <form onSubmit={handleSubmit} className="space-y-4">
          <div>
            <label htmlFor="login-email" className="block text-sm font-medium text-ink-soft">
              Work email
            </label>
            <div className="relative mt-1.5">
              <Mail aria-hidden="true" strokeWidth={1.75} className="pointer-events-none absolute top-1/2 left-3 h-4 w-4 -translate-y-1/2 text-dim" />
              <input
                id="login-email"
                type="email"
                autoComplete="email"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="name@company.com"
                className="w-full border border-line-strong bg-surface py-2.5 pr-3 pl-9 text-sm text-ink placeholder:text-dim focus:border-accent focus:ring-2 focus:ring-accent/20 focus:outline-none"
              />
            </div>
          </div>
          <div>
            <label htmlFor="login-password" className="block text-sm font-medium text-ink-soft">
              Password
            </label>
            <div className="relative mt-1.5">
              <Lock aria-hidden="true" strokeWidth={1.75} className="pointer-events-none absolute top-1/2 left-3 h-4 w-4 -translate-y-1/2 text-dim" />
              <input
                id="login-password"
                type="password"
                autoComplete="current-password"
                required
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="Enter your password"
                className="w-full border border-line-strong bg-surface py-2.5 pr-3 pl-9 text-sm text-ink placeholder:text-dim focus:border-accent focus:ring-2 focus:ring-accent/20 focus:outline-none"
              />
            </div>
          </div>
          <button
            type="submit"
            disabled={submitting}
            className="mt-1 inline-flex w-full items-center justify-center gap-2 bg-accent px-4 py-2.5 text-sm font-semibold text-on-accent transition-colors hover:bg-accent-hover focus:ring-2 focus:ring-accent focus:ring-offset-2 focus:ring-offset-canvas focus:outline-none disabled:cursor-not-allowed disabled:opacity-60"
          >
            {submitting ? (
              <>
                <Loader2 aria-hidden="true" className="h-4 w-4 animate-spin" />
                Signing in…
              </>
            ) : (
              "Sign in"
            )}
          </button>
        </form>

        {import.meta.env.DEV && (
          <div className="mt-10">
            <p className="kicker">Demo accounts</p>
            <p className="mt-1 text-xs text-dim">
              Choose an account to sign in with its demo credentials.
            </p>
            <ul className="mt-4 divide-y divide-line border border-line">
              {DEMO_USERS.map((demo) => (
                <li key={demo.email} className="flex flex-wrap items-center gap-3 px-3 py-3">
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-baseline gap-2">
                      <span className="text-sm font-medium text-ink">{demo.name}</span>
                      <span className="stamp tone-muted">{demo.role}</span>
                    </div>
                    <div className="mt-0.5 truncate font-mono text-[11px] text-dim">
                      {demo.email}
                    </div>
                  </div>
                  <button
                    type="button"
                    disabled={submitting}
                    onClick={() => void signInDemo(demo.email, demo.password)}
                    className="border border-line-strong bg-canvas px-2.5 py-1 text-[11px] font-semibold tracking-wide text-ink-soft uppercase hover:bg-lift disabled:opacity-60"
                  >
                    {demoEmail === demo.email ? "Signing in…" : "Sign in"}
                  </button>
                </li>
              ))}
            </ul>
          </div>
        )}
      </main>
    </div>
  );
}
