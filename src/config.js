/**
 * Every environment variable the application reads, in one place.
 *
 * Checked at boot rather than on first use: a missing DATABASE_URL should
 * stop the process immediately, not three screens into a teacher's evening.
 * The AI credential is the one exception - without it the app still runs,
 * says so in the UI, and marks nothing. An honest "not configured" beats a
 * fabricated grade.
 *
 * The .env file, where there is one, is read before any of this: see env.js
 * for why that happens here rather than on the command line.
 */
import { loadEnv } from "./env.js";

loadEnv();

const required = (name) => {
  const value = process.env[name];
  if (!value) {
    console.error(`FATAL: ${name} is not set. Copy .env.example to .env and fill it in.`);
    process.exit(1);
  }
  return value;
};

const int = (name, fallback) => Number(process.env[name] ?? fallback);

export const config = {
  env: process.env.NODE_ENV ?? "development",
  port: int("PORT", 8080),

  /**
   * Supabase Postgres. Port 5432 (session mode), never the 6543 pooler.
   *
   * A SQLAlchemy-style scheme (`postgresql+psycopg://`) is accepted and
   * normalised: the connection string is usually copied from somewhere else,
   * and refusing it over a driver suffix no client here uses would be a
   * pointless half-hour for whoever is deploying.
   */
  databaseUrl: required("DATABASE_URL").replace(/^postgres(ql)?\+\w+:/, "postgresql:"),

  /** Signs session tokens. Rotating it signs everyone out, which is the point. */
  secret: required("SECRET_KEY"),
  sessionHours: int("SESSION_HOURS", 12),

  /** Supabase Storage holds the uploaded scripts; the container's disk is ephemeral. */
  supabaseUrl: (process.env.SUPABASE_URL ?? "").replace(/\/$/, ""),
  supabaseKey: process.env.SUPABASE_SERVICE_ROLE_KEY ?? "",
  /** Used only to ask Supabase Auth who a Google token belongs to. Public by
   *  design; the service role key would also work and is needlessly strong. */
  supabaseAnonKey: process.env.SUPABASE_ANON_KEY ?? "",
  bucket: process.env.STORAGE_BUCKET ?? "answer-sheets",

  /**
   * The address the browser knows this deployment by.
   *
   * Only needed behind a reverse proxy that does not forward the original
   * scheme and host - cPanel, Plesk, and anything else where Apache or
   * LiteSpeed terminates TLS and talks plain HTTP to the application. Left
   * empty, the origin is taken from the request, which is right when the
   * proxy sets X-Forwarded-Proto and X-Forwarded-Host, and right again when
   * there is no proxy at all. Set it if Google sign-in comes back to an
   * http:// address on a site served over https://.
   */
  publicUrl: (process.env.PUBLIC_URL ?? "").trim().replace(/\/$/, ""),

  /**
   * Who may sign in with Google, and where they land.
   *
   * SIGNUP_DOMAIN decides who gets an account made for them on first arrival:
   * unset, nobody - only people already in `users` may sign in; "*", anyone
   * with an address Google has verified; a domain such as "example.edu", only
   * that domain's staff. Open sign-up is right for a product anyone may try
   * and wrong for an institution marking real students, where a teacher
   * account should be handed out rather than taken.
   *
   * SIGNUP_COLLEGE_CODE decides what a new account joins. Set, everyone lands
   * in that one workspace and shares its history - right for a single college
   * whose staff mark together. Unset, each person gets a workspace of their
   * own, so strangers who sign up never see each other's scripts.
   */
  signupDomain: (process.env.SIGNUP_DOMAIN ?? "").trim().toLowerCase(),
  signupCollegeCode: (process.env.SIGNUP_COLLEGE_CODE ?? "").trim(),

  ai: {
    key: process.env.DEEPSEEK_API_KEY ?? "",
    baseUrl: (process.env.DEEPSEEK_BASE_URL ?? "https://api.deepseek.com").replace(/\/$/, ""),
    /**
     * Two models, because the split is not a preference: v4-pro is text-only,
     * so anything carrying an image is routed to the vision model instead.
     */
    model: process.env.DEEPSEEK_MODEL ?? "deepseek-v4-pro",
    visionModel: process.env.DEEPSEEK_VISION_MODEL ?? "deepseek-flash",
    maxTokens: int("AI_MAX_TOKENS", 8000),
    timeoutMs: int("AI_TIMEOUT_SECONDS", 180) * 1000,
    retries: int("AI_RETRY_LIMIT", 2),
  },

  uploads: {
    maxBytes: int("MAX_UPLOAD_MB", 25) * 1024 * 1024,
    allowedTypes: new Set(["application/pdf", "image/jpeg", "image/png"]),
  },
};

/** False when no AI credential is present: the API says so instead of guessing. */
export const aiConfigured = () => Boolean(config.ai.key);

/** True once a place to put uploaded scripts exists. */
export const storageConfigured = () => Boolean(config.supabaseUrl && config.supabaseKey);
