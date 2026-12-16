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
