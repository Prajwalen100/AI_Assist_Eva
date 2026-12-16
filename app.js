/**
 * The startup file for shared hosting (cPanel / Phusion Passenger).
 *
 * MilesWeb and most cPanel hosts do not run `npm start`. They ask for one
 * "application startup file" and load it themselves, with no command-line
 * flags and no shell. This is that file; the application proper is in
 * src/server.js, which is also what `npm start` runs, so there is one code
 * path and not two.
 *
 * Passenger replaces Node's `listen()` with its own, so whatever port
 * src/server.js asks for is ignored and the request comes in over the socket
 * Passenger opened. Nothing here needs to know that.
 *
 * If the panel rejects this file with ERR_REQUIRE_ESM, point it at app.cjs
 * instead - same thing, loaded the other way round, for an older Node.
 */
import "./src/server.js";
