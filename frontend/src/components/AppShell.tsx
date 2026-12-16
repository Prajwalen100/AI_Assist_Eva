"use client";

/**
 * The signed-in frame.
 *
 * Two destinations, because there are two things to do: mark something, or
 * look at something already marked. Everything a teacher needs is on the
 * Evaluate page itself, so there is nothing else to navigate to.
 */
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";

import { useAuth } from "@/lib/auth";
import { play, setSoundEnabled, soundEnabled } from "@/lib/sound";

import { Logo, Wordmark } from "./Logo";
import { Button } from "./ui";

const NAV = [
  { href: "/evaluate", label: "Evaluate" },
  { href: "/history", label: "History" },
];

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const { user, college, logout } = useAuth();

  return (
    <div className="relative min-h-screen bg-canvas">
      <div aria-hidden className="aurora" />
      <header className="glass sticky top-0 z-30 border-x-0 border-t-0 rounded-none">
        <div className="mx-auto flex h-16 max-w-5xl items-center gap-3 px-4 sm:gap-6 sm:px-6">
          {/* The wordmark loses its text below `sm`: at 390px the mark alone
              still identifies the app, and the two nav pills plus sign-out
              need the width more than the word does. */}
          <Link href="/evaluate" className="flex min-h-11 shrink-0 items-center">
            <span className="sm:hidden">
              <Logo className="h-9 w-9" />
            </span>
            <span className="hidden sm:block">
              <Wordmark />
            </span>
          </Link>

          <nav className="flex min-w-0 items-center gap-1">
            {NAV.map((item) => {
              const active = pathname.startsWith(item.href);
              return (
                <Link
                  key={item.href}
                  href={item.href}
                  aria-current={active ? "page" : undefined}
                  className={`flex min-h-11 shrink-0 items-center rounded-full px-3.5 text-sm transition-all duration-200 sm:px-4 ${
                    active
                      ? "bg-ink-900 font-medium text-white shadow-soft"
                      : "text-ink-500 hover:bg-ink-100 hover:text-ink-900"
                  }`}
                >
                  {item.label}
                </Link>
              );
            })}
          </nav>

          <div className="ml-auto flex shrink-0 items-center gap-2 sm:gap-3">
            <span className="hidden sm:block">
              <SoundToggle />
            </span>
            <span className="hidden text-right text-sm leading-tight text-ink-700 lg:block">
              {user?.full_name}
            </span>
            {/* Below `sm` this is an icon button: a 44px target that cannot
                wrap, rather than a two-word label fighting for the gutter. */}
            <button
              onClick={logout}
              aria-label="Sign out"
              className="flex h-11 w-11 items-center justify-center rounded-full border border-ink-200
                         bg-white/70 text-ink-600 transition-colors hover:bg-white hover:text-ink-900 sm:hidden"
            >
              <svg
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="1.75"
                strokeLinecap="round"
                strokeLinejoin="round"
                className="h-5 w-5"
                aria-hidden
              >
                <path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4" />
                <path d="m16 17 5-5-5-5M21 12H9" />
              </svg>
            </button>
            <span className="hidden sm:block">
              <Button variant="secondary" onClick={logout}>
                Sign out
              </Button>
            </span>
          </div>
        </div>
      </header>

      {/* Keyed on the path so the entrance animation replays per navigation. */}
      <main
        key={pathname}
        className="page-enter relative z-10 px-5 py-8 sm:px-6 sm:py-10"
      >
        {children}
      </main>
    </div>
  );
}


/**
 * Sound on/off.
 *
 * Off by default and remembered. Audio that plays unasked in a staff room
 * is a reason to close the tab, so this is strictly opt-in.
 */
function SoundToggle() {
  // Read on mount, not during render: localStorage does not exist on the
  // server, and disagreeing with the server render is a hydration error.
  const [on, setOn] = useState(false);
  useEffect(() => setOn(soundEnabled()), []);

  return (
    <button
      onClick={() => {
        const next = !on;
        setSoundEnabled(next);
        setOn(next);
        // Confirm AFTER enabling and inside the click: a browser will not
        // start audio outside a user gesture, so this is the one moment the
        // first sound can actually be heard.
        if (next) play("upload");
      }}
      aria-pressed={on}
      aria-label={on ? "Turn sounds off" : "Turn sounds on"}
      title={on ? "Sounds on" : "Sounds off"}
      className={`flex h-11 w-11 items-center justify-center rounded-full border transition-colors ${
        on
          ? "border-brand-200 bg-brand-50 text-brand-600"
          : "border-ink-200 bg-white/70 text-ink-400 hover:text-ink-700"
      }`}
    >
      <svg
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.75"
        strokeLinecap="round"
        strokeLinejoin="round"
        className="h-5 w-5"
        aria-hidden
      >
        <path d="M11 5 6 9H3v6h3l5 4z" />
        {on ? (
          <path d="M15.5 8.5a5 5 0 0 1 0 7M18.5 5.5a9 9 0 0 1 0 13" />
        ) : (
          <path d="m17 9 4 6M21 9l-4 6" />
        )}
      </svg>
    </button>
  );
}
