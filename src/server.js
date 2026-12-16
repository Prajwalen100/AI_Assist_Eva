/**
 * The whole application: one Node process serving the API and the UI.
 *
 * There is no second service, no build step and no bundler. The browser is
 * handed ES modules as they are written, the API answers on the same origin,
 * and the two share a port - so there is no CORS to configure, no API
 * hostname to wire up, and one thing to deploy.
 *
 * It idles at about 60 MB and starts in well under a second, which is what
 * lets it live on the smallest instance a host sells.
 */
import { createReadStream } from "node:fs";
import { stat } from "node:fs/promises";
import { extname, join, normalize } from "node:path";
import { fileURLToPath } from "node:url";

import { serve } from "@hono/node-server";
import { Hono } from "hono";

import { api } from "./routes.js";
import { AppError } from "./errors.js";
import { aiConfigured, config, storageConfigured } from "./config.js";
import { close } from "./db.js";

const WEB_ROOT = fileURLToPath(new URL("../web", import.meta.url));

const MIME = {
  ".html": "text/html; charset=utf-8",
  ".js": "text/javascript; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".svg": "image/svg+xml",
  ".png": "image/png",
  ".webmanifest": "application/manifest+json",
  ".woff2": "font/woff2",
};

const app = new Hono();

app.route("/api", api);

/** The health check answers before anything else can fail. */
app.get("/health", (c) => c.json({ status: "ok" }));

/**
 * Static files, and the single page behind every other path.
 *
 * Assets are fingerprinted by nothing, so they are served with a short cache
 * and revalidation rather than a long one: an immutable header on app.js is
 * how a deploy leaves half the users on yesterday's code.
 */
app.get("*", async (c) => {
  const path = decodeURIComponent(new URL(c.req.url).pathname);
  const candidate = join(WEB_ROOT, normalize(path).replace(/^(\.\.[/\\])+/, ""));

  let file = candidate;
  let info = await stat(candidate).catch(() => null);
  if (!info?.isFile()) {
    // Any unknown path is a client-side route: serve the app and let it decide.
    file = join(WEB_ROOT, "index.html");
    info = await stat(file).catch(() => null);
    if (!info) return c.text("Not found", 404);
  }

  return new Response(createReadStream(file), {
    headers: {
      "Content-Type": MIME[extname(file)] ?? "application/octet-stream",
      "Content-Length": String(info.size),
      "Cache-Control":
        extname(file) === ".html"
          ? "no-cache"
          : extname(file) === ".woff2"
            ? "public, max-age=31536000, immutable"
            : "public, max-age=300",
    },
  });
});

/**
 * One place where a failure becomes a response.
 *
 * Anything that is not an AppError is a bug: it is logged in full and
 * reported as a bare 500, because an internal message in a browser is how
 * schema details and file paths get published.
 */
app.onError((error, c) => {
  if (error instanceof AppError) {
    return c.json(
      { error: { code: error.code, message: error.message, details: error.details } },
      error.status,
    );
  }
  if (error instanceof SyntaxError) {
    return c.json({ error: { code: "BAD_REQUEST", message: "Malformed request body." } }, 400);
  }
  console.error("unhandled", error);
  return c.json(
    { error: { code: "INTERNAL_ERROR", message: "Something went wrong at our end." } },
    500,
  );
});

const server = serve({ fetch: app.fetch, port: config.port }, ({ port }) => {
  console.log(`evalu listening on :${port} (${config.env})`);
  if (!aiConfigured()) {
    console.warn("  AI: NOT CONFIGURED - nothing will be marked automatically (DEEPSEEK_API_KEY)");
  }
  if (!storageConfigured()) {
    console.warn("  Storage: NOT CONFIGURED - uploads will be refused (SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY)");
  }
});

/** Finish the request in flight, close the pool, then exit. */
const shutdown = () => {
  server.close(async () => {
    await close();
    process.exit(0);
  });
};
process.on("SIGTERM", shutdown);
process.on("SIGINT", shutdown);
