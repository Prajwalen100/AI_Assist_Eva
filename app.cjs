/**
 * The same startup file as app.js, for a Passenger on a Node old enough that
 * `require()` cannot load an ES module (before 20.19 / 22.12).
 *
 * CommonJS whatever package.json says, because of the .cjs extension, and it
 * reaches the real entry point through a dynamic import, which every Node
 * since 12 can do. Use this one only if app.js fails with ERR_REQUIRE_ESM.
 */
const { pathToFileURL } = require("node:url");
const { join } = require("node:path");

import(pathToFileURL(join(__dirname, "src", "server.js")).href).catch((error) => {
  console.error("evalu failed to start:", error);
  process.exit(1);
});
