import type { Metadata } from "next";
import { Inter, Poppins } from "next/font/google";

import "./globals.css";
import { AuthProvider } from "@/lib/auth";

/**
 * Two faces, with distinct jobs.
 *
 * Poppins is geometric and friendly, used only for headings and figures.
 * Inter carries everything that has to be read closely - table cells,
 * transliteration, feedback text - because it is far better at small sizes
 * and at dense numerals than a geometric face is.
 *
 * `display: "swap"` so text is readable before the webfont lands, and both
 * declare real fallbacks so a blocked font never leaves the page unstyled.
 */
const display = Poppins({
  subsets: ["latin"],
  weight: ["500", "600", "700"],
  variable: "--font-display",
  display: "swap",
  fallback: ["ui-sans-serif", "system-ui", "Segoe UI", "sans-serif"],
});

const body = Inter({
  subsets: ["latin"],
  variable: "--font-body",
  display: "swap",
  fallback: ["ui-sans-serif", "system-ui", "Segoe UI", "sans-serif"],
});

export const metadata: Metadata = {
  title: {
    default: "Evalu — AI-assisted answer sheet evaluation",
    template: "%s · Evalu",
  },
  description:
    "Upload a question paper and an answer script in Hindi or English. The "
    + "AI marks each answer and shows the evidence; the teacher approves.",
};

/**
 * The API base, normalised.
 *
 * Three shapes are accepted, because three are in use:
 *   "/api/v1"                    same origin - the single-service image,
 *                                where next.config.ts proxies to uvicorn
 *   "evalu-api.onrender.com"     a bare hostname, as Render's `fromService`
 *                                hands it over; render.yaml cannot
 *                                interpolate, so the scheme is added here
 *   "http://127.0.0.1:8000/..."  a full URL, as compose and `next dev` use
 *
 * Normalising all three here means the same variable works whether Render
 * filled it in or a human did.
 */
function apiBase(): string {
  const raw = (
    process.env.API_BASE_URL ??
    process.env.NEXT_PUBLIC_API_BASE_URL ??
    "http://127.0.0.1:8000/api/v1"
  ).trim();

  // A root-relative value ("/api/v1") means the API is served from this
  // same origin, by the reverse proxy in next.config.ts. There is no host
  // to add, and prefixing a scheme would corrupt it into "https:///api/v1".
  if (raw.startsWith("/")) {
    const rel = raw.replace(/\/+$/, "");
    return rel.endsWith("/api/v1") ? rel : `${rel}/api/v1`;
  }

  // A bare host gets https:// - Render serves nothing over plain http.
  const withScheme = /^https?:\/\//.test(raw) ? raw : `https://${raw}`;
  const trimmed = withScheme.replace(/\/+$/, "");
  return trimmed.endsWith("/api/v1") ? trimmed : `${trimmed}/api/v1`;
}

export default function RootLayout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en" className={`${display.variable} ${body.variable}`}>
      <body className="bg-canvas text-ink-900 antialiased">
        {/*
          The API URL, handed to the browser at request time.

          This layout is a server component, so `process.env` is read when
          the page is served rather than when it was built. That is what
          lets one built image be deployed anywhere - baking the URL into
          the bundle would pin the image to one environment.

          JSON.stringify both escapes the value and quotes it, so a stray
          character in an env var cannot break out of the script.
        */}
        <script
          dangerouslySetInnerHTML={{
            __html: `window.__API_BASE__=${JSON.stringify(apiBase())};`,
          }}
        />
        <AuthProvider>{children}</AuthProvider>
      </body>
    </html>
  );
}
