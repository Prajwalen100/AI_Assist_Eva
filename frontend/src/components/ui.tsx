"use client";

/**
 * Shared UI primitives.
 *
 * One of each, used everywhere, so the two screens cannot drift apart. Every
 * component animates on entrance or on hover, never on a loop and never on a
 * value: a mark that moves is a mark you cannot read. The global
 * reduced-motion block in globals.css switches all of it off.
 */
import { ApiError } from "@/lib/api";

type Variant = "primary" | "secondary" | "danger" | "ghost";

const VARIANTS: Record<Variant, string> = {
  primary:
    "bg-ink-900 text-white shadow-soft hover:bg-ink-800 hover:shadow-lift " +
    "disabled:hover:bg-ink-900 disabled:hover:shadow-soft",
  secondary:
    "bg-white text-ink-800 ring-1 ring-inset ring-ink-200 hover:bg-ink-50 " +
    "hover:ring-ink-300 hover:shadow-soft",
  danger: "bg-red-600 text-white shadow-soft hover:bg-red-500",
  ghost: "text-ink-600 hover:bg-ink-100 hover:text-ink-900",
};

export function Button({
  variant = "primary",
  className = "",
  loading = false,
  children,
  ...props
}: React.ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: Variant;
  loading?: boolean;
}) {
  return (
    <button
      {...props}
      disabled={props.disabled || loading}
      className={
        "inline-flex min-h-11 items-center justify-center gap-2 rounded-full " +
        "px-4 py-2 text-sm font-medium transition-all duration-200 ease-out " +
        "hover:-translate-y-px active:translate-y-0 active:scale-[0.985] " +
        "disabled:cursor-not-allowed disabled:opacity-50 " +
        "disabled:hover:translate-y-0 " +
        `${VARIANTS[variant]} ${className}`
      }
    >
      {loading && <Spinner className="h-3.5 w-3.5" />}
      {children}
    </button>
  );
}

export function Spinner({ className = "h-4 w-4" }: { className?: string }) {
  return (
    <svg className={`animate-spin ${className}`} viewBox="0 0 24 24" fill="none">
      <circle
        className="opacity-25"
        cx="12"
        cy="12"
        r="10"
        stroke="currentColor"
        strokeWidth="4"
      />
      <path
        className="opacity-75"
        fill="currentColor"
        d="M4 12a8 8 0 018-8v4a4 4 0 00-4 4H4z"
      />
    </svg>
  );
}

export function Card({
  title,
  description,
  actions,
  children,
  className = "",
  /** Lifts on hover. For a card that is itself a link or a target. */
  interactive = false,
  /** Mainly for `animationDelay`, to stagger a list. */
  style,
}: {
  title?: React.ReactNode;
  description?: React.ReactNode;
  actions?: React.ReactNode;
  children?: React.ReactNode;
  className?: string;
  interactive?: boolean;
  style?: React.CSSProperties;
}) {
  return (
    <section
      style={style}
      className={
        "glass rounded-2xl transition-all duration-300 ease-out " +
        (interactive
          ? "hover:-translate-y-1 hover:border-ink-200 hover:shadow-lift "
          : "") +
        className
      }
    >
      {(title || actions) && (
        <header className="flex flex-wrap items-start justify-between gap-3 border-b border-white/60 px-6 py-4">
          <div>
            {title && (
              <h2 className="font-display text-base font-semibold text-ink-900">
                {title}
              </h2>
            )}
            {description && (
              <p className="mt-0.5 text-sm text-ink-500">{description}</p>
            )}
          </div>
          {actions && <div className="flex items-center gap-2">{actions}</div>}
        </header>
      )}
      <div className="px-6 py-5">{children}</div>
    </section>
  );
}

export function Field({
  label,
  hint,
  required,
  children,
}: {
  label: string;
  hint?: string;
  required?: boolean;
  children: React.ReactNode;
}) {
  return (
    <label className="block">
      <span className="block text-sm font-medium text-ink-700">
        {label}
        {required && <span className="text-red-600"> *</span>}
      </span>
      <div className="mt-1.5">{children}</div>
      {hint && <span className="mt-1.5 block text-xs text-ink-400">{hint}</span>}
    </label>
  );
}

const CONTROL =
  "block w-full rounded-xl border-0 bg-white px-3.5 py-2.5 text-sm text-ink-900 " +
  "ring-1 ring-inset ring-ink-200 transition-all duration-200 " +
  "placeholder:text-ink-300 hover:ring-ink-300 " +
  "focus:outline-none focus:ring-2 focus:ring-inset focus:ring-brand-500 " +
  "disabled:bg-ink-50 disabled:text-ink-400";

export function Input(props: React.InputHTMLAttributes<HTMLInputElement>) {
  return <input {...props} className={`${CONTROL} ${props.className ?? ""}`} />;
}

export function Alert({
  tone = "info",
  title,
  children,
  actions,
}: {
  tone?: "info" | "warning" | "error" | "success";
  title?: React.ReactNode;
  children?: React.ReactNode;
  actions?: React.ReactNode;
}) {
  const tones = {
    info: "border-sky-200 bg-sky-50 text-sky-900",
    warning: "border-amber-200 bg-amber-50 text-amber-900",
    error: "border-red-200 bg-red-50 text-red-900",
    success: "border-emerald-200 bg-emerald-50 text-emerald-900",
  };
  return (
    <div
      className={`animate-scale-in rounded-xl border px-4 py-3 text-sm ${tones[tone]}`}
    >
      {title && <p className="font-semibold">{title}</p>}
      {children && <div className={title ? "mt-1" : ""}>{children}</div>}
      {actions && <div className="mt-2.5 flex gap-2">{actions}</div>}
    </div>
  );
}

/**
 * Renders an API failure.
 *
 * A missing credential gets a different voice from a crash: it names the
 * variables to set, because that is the whole fix.
 */
export function ErrorState({
  error,
  onRetry,
}: {
  error: unknown;
  onRetry?: () => void;
}) {
  if (error instanceof ApiError) {
    const requiredEnv = error.details?.required_env as string[] | undefined;
    return (
      <Alert
        tone={error.isNotConfigured ? "warning" : "error"}
        title={error.isNotConfigured ? "Not configured" : "Something went wrong"}
        actions={
          onRetry && (
            <Button variant="secondary" onClick={onRetry}>
              Try again
            </Button>
          )
        }
      >
        <p>{error.message}</p>
        {requiredEnv?.length ? (
          <p className="mt-2">
            Set{" "}
            {requiredEnv.map((name, index) => (
              <span key={name}>
                {index > 0 && ", "}
                <code className="rounded bg-white/70 px-1 py-0.5 font-mono text-xs">
                  {name}
                </code>
              </span>
            ))}{" "}
            on the backend and restart it.
          </p>
        ) : null}
        <p className="mt-2 font-mono text-xs opacity-70">{error.code}</p>
      </Alert>
    );
  }
  return (
    <Alert tone="error" title="Something went wrong">
      <p>{String(error)}</p>
    </Alert>
  );
}

export function EmptyState({
  title,
  description,
  action,
}: {
  title: string;
  description?: string;
  action?: React.ReactNode;
}) {
  return (
    <div className="animate-fade-up rounded-2xl border border-dashed border-ink-200 bg-ink-50/40 px-6 py-12 text-center">
      <p className="font-display text-sm font-semibold text-ink-900">{title}</p>
      {description && (
        <p className="mx-auto mt-1 max-w-md text-sm text-ink-500">
          {description}
        </p>
      )}
      {action && <div className="mt-5">{action}</div>}
    </div>
  );
}

export function Loading({ label = "Loading…" }: { label?: string }) {
  return (
    <div className="flex animate-fade-in items-center gap-2 px-1 py-8 text-sm text-ink-400">
      <Spinner />
      {label}
    </div>
  );
}

/** A shaped placeholder, preferred over a spinner when the shape is known. */
export function Skeleton({ className = "h-4 w-full" }: { className?: string }) {
  return <div className={`skeleton ${className}`} aria-hidden />;
}
