"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";

import { ApiError } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { Alert, Button, Card, Field, Input } from "@/components/ui";

/**
 * The demo accounts seeded by backend/scripts/dev_bootstrap.py.
 *
 * Shown only when the API base points at localhost: these are development
 * credentials, and listing them against a real deployment would be an
 * invitation. The real check is on the server, which refuses to seed them
 * when APP_ENV=production.
 */
/** One account. There is one kind of user, so there is one way in. */
const DEMO_ACCOUNT = {
  email: "teacher@demo-college.example",
  password: "ChangeMe-Demo-123",
};
const DEMO_PASSWORD = DEMO_ACCOUNT.password;

export default function LoginPage() {
  const router = useRouter();
  const { login, user, loading } = useAuth();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<ApiError | null>(null);
  const [submitting, setSubmitting] = useState(false);

  // NEXT_PUBLIC_* values are inlined at build time and identical on the server
  // and in the browser, so this needs no `typeof window` guard. Guarding it
  // would render a different tree on each side and break hydration.
  const isLocal = /localhost|127\.0\.0\.1/.test(
    process.env.NEXT_PUBLIC_API_BASE_URL ?? "127.0.0.1",
  );

  useEffect(() => {
    if (!loading && user) {
      router.replace("/evaluate");
    }
  }, [user, loading, router]);

  async function onSubmit(event: React.FormEvent) {
    event.preventDefault();
    setSubmitting(true);
    setError(null);
    try {
      await login(email.trim(), password);
      router.replace("/");
    } catch (caught) {
      setError(
        caught instanceof ApiError
          ? caught
          : new ApiError(0, "UNKNOWN", String(caught)),
      );
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="grid min-h-screen lg:grid-cols-[1.05fr_1fr]">
      {/* ----------------------------------------------------- the pitch */}
      <aside className="relative hidden overflow-hidden bg-ink-900 p-12 text-white lg:flex lg:flex-col lg:justify-between">
        <div
          aria-hidden
          className="pointer-events-none absolute -right-32 top-[-10%] h-[28rem] w-[28rem] rounded-full bg-brand-500/25 blur-3xl"
        />
        <div
          aria-hidden
          className="pointer-events-none absolute -bottom-40 -left-24 h-[26rem] w-[26rem] rounded-full bg-brand-400/15 blur-3xl"
        />

        <div className="relative animate-fade-up">
          <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-brand-500 shadow-soft">
            <svg
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
              strokeLinecap="round"
              strokeLinejoin="round"
              className="h-5 w-5"
              aria-hidden
            >
              <path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z" />
              <path d="m9 13.5 2 2 4-4.5" />
            </svg>
          </span>
        </div>

        <div className="relative max-w-lg">
          <h2
            className="animate-fade-up font-display text-[2.75rem] font-bold leading-[1.1] tracking-tight"
            style={{ animationDelay: "60ms" }}
          >
            Upload it.
            <br />
            <span className="text-brand-300">See what&rsquo;s right.</span>
          </h2>
          <p
            className="mt-5 animate-fade-up text-[15px] leading-relaxed text-white/70"
            style={{ animationDelay: "140ms" }}
          >
            Upload a question paper and an answer sheet &mdash; or one file
            with both. The AI marks every answer and shows you why. You change
            anything that is wrong and approve it.
          </p>

          <ul className="mt-9 space-y-3.5">
            {[
              "One file or two \u2014 questions and answers together works",
              "Every mark comes with the evidence behind it",
              "Nothing is final until you approve it",
            ].map((line, index) => (
              <li
                key={line}
                className="flex animate-fade-up items-start gap-3 text-sm text-white/80"
                style={{ animationDelay: `${220 + index * 70}ms` }}
              >
                <span className="mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-brand-500/25 text-brand-200">
                  <svg
                    viewBox="0 0 24 24"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="2.5"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    className="h-3 w-3"
                    aria-hidden
                  >
                    <path d="m5 12 5 5L20 7" />
                  </svg>
                </span>
                {line}
              </li>
            ))}
          </ul>
        </div>

        <p
          className="relative animate-fade-up text-xs text-white/40"
          style={{ animationDelay: "480ms" }}
        >
          Sociology and Psychology · Hindi handwritten answer sheets
        </p>
      </aside>

      {/* ------------------------------------------------------ the form */}
      <div className="flex items-center justify-center px-5 py-12 sm:px-8">
        <div className="w-full max-w-md">
          <div className="mb-7 animate-fade-up">
            <h1 className="font-display text-2xl font-bold text-ink-900">
              Sign in
            </h1>
            <p className="mt-1.5 text-sm text-ink-500">
              AI-assisted marking of Hindi handwritten answer sheets, reviewed
              and approved by teachers.
            </p>
          </div>

          <Card className="animate-fade-up" style={{ animationDelay: "60ms" }}>
            <form onSubmit={onSubmit} className="space-y-4">
              <Field label="Email" required>
                <Input
                  type="email"
                  autoComplete="username"
                  required
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder="you@college.edu"
                />
              </Field>
              <Field label="Password" required>
                <Input
                  type="password"
                  autoComplete="current-password"
                  required
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                />
              </Field>

              {error && (
                <Alert tone="error">
                  {error.code === "NETWORK_ERROR" ? (
                    <>
                      <p>{error.message}</p>
                      <p className="mt-1 text-xs">
                        Start it with{" "}
                        <code className="font-mono">
                          python -m uvicorn app.main:app --port 8077
                        </code>{" "}
                        in <code className="font-mono">backend/</code>.
                      </p>
                    </>
                  ) : (
                    <p>{error.message}</p>
                  )}
                </Alert>
              )}

              <Button type="submit" className="w-full" loading={submitting}>
                Sign in
              </Button>
            </form>
          </Card>

          {isLocal && (
            <button
              type="button"
              onClick={() => {
                setEmail(DEMO_ACCOUNT.email);
                setPassword(DEMO_ACCOUNT.password);
              }}
              className="mt-4 flex w-full animate-fade-up items-center justify-between gap-3
                         rounded-2xl border border-white/70 bg-white/60 px-5 py-4 text-left
                         backdrop-blur transition-all duration-200 hover:-translate-y-px hover:bg-white/80"
            >
              <span>
                <span className="block text-sm font-medium text-ink-800">
                  Use the demo account
                </span>
                <span className="mt-0.5 block font-mono text-xs text-ink-400">
                  {DEMO_ACCOUNT.email}
                </span>
              </span>
              <span className="shrink-0 text-sm font-medium text-brand-600">
                Fill in →
              </span>
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
