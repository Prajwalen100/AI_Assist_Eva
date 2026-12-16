import type { NextConfig } from "next";

/**
 * Next.js 16 ships two experimental routing features behind flags:
 * `cacheComponents` and `partialPrefetching`. Both were enabled by the
 * scaffold. `partialPrefetching` runs an "instant navigation" validation pass
 * that DROPS route segments it cannot validate, which prevented the client
 * bundle from hydrating (forms submitted natively, no React event handlers).
 * This application does not rely on either feature, so both stay off.
 */
const nextConfig: NextConfig = {
  // Emit .next/standalone so the production image carries a server and only
  // the node_modules it actually imports, instead of the whole dev tree.
  output: "standalone",
  // The repository root holds a second lockfile; without this, the build
  // infers the wrong workspace root and warns on every run.
  outputFileTracingRoot: __dirname,
  /**
   * Same-origin API proxy, for the single-service deployment.
   *
   * The combined image runs uvicorn on 127.0.0.1:8000 and this server on
   * $PORT, and only this server is published. Forwarding /api/v1 and
   * /health to the backend means the browser talks to one origin, so CORS
   * never enters into it and no API hostname has to be configured.
   *
   * The port is fixed rather than read from the environment because Next
   * evaluates rewrites at BUILD time and bakes them into the route
   * manifest; a runtime value would not be seen. It is container-internal,
   * so nothing outside depends on it. docker-compose and `next dev` are
   * unaffected: there the backend is reached by its own URL instead.
   */
  async rewrites() {
    return [
      { source: "/api/v1/:path*", destination: "http://127.0.0.1:8000/api/v1/:path*" },
      { source: "/health", destination: "http://127.0.0.1:8000/health" },
    ];
  },
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
