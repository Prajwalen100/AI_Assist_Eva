/**
 * Sessions and passwords, on the standard library.
 *
 * A signed token and a salted hash are forty lines of `node:crypto`, so
 * there is no bcrypt build to go wrong on a deploy and no JWT library to
 * keep patched. scrypt is deliberately slow and memory-hard; the cost below
 * is the Node default, which is comfortable on a small instance and
 * expensive for anyone with a stolen password table.
 */
import { createHmac, randomBytes, scrypt, timingSafeEqual } from "node:crypto";
import { promisify } from "node:util";

import { config } from "./config.js";
import { unauthorized } from "./errors.js";

const scryptAsync = promisify(scrypt);
const KEY_LENGTH = 64;

// ------------------------------------------------------------------ passwords

export async function hashPassword(password) {
  const salt = randomBytes(16);
  const key = await scryptAsync(password, salt, KEY_LENGTH);
  return `scrypt$${salt.toString("base64url")}$${key.toString("base64url")}`;
}

export async function verifyPassword(password, stored) {
  const [scheme, salt, expected] = String(stored ?? "").split("$");
  if (scheme !== "scrypt" || !salt || !expected) return false;
  const key = await scryptAsync(password, Buffer.from(salt, "base64url"), KEY_LENGTH);
  const known = Buffer.from(expected, "base64url");
  return known.length === key.length && timingSafeEqual(known, key);
}

// --------------------------------------------------------------------- tokens

const b64 = (value) => Buffer.from(JSON.stringify(value)).toString("base64url");
const signature = (body) =>
  createHmac("sha256", config.secret).update(body).digest("base64url");

/** A compact JWT (HS256). The claims are read by this service and nobody else. */
export function issueToken(user) {
  const now = Math.floor(Date.now() / 1000);
  const header = b64({ alg: "HS256", typ: "JWT" });
  const payload = b64({
    sub: user.id,
    college: user.college_id,
    email: user.email,
    iat: now,
    exp: now + config.sessionHours * 3600,
  });
  const body = `${header}.${payload}`;
  return `${body}.${signature(body)}`;
}

export function readToken(token) {
  const parts = String(token ?? "").split(".");
  if (parts.length !== 3) throw unauthorized("Sign in again.");

  const body = `${parts[0]}.${parts[1]}`;
  const expected = Buffer.from(signature(body));
  const given = Buffer.from(parts[2]);
  // Length is checked first: timingSafeEqual throws on a mismatch, and a
  // thrown exception is itself a signal worth not giving away.
  if (expected.length !== given.length || !timingSafeEqual(expected, given)) {
    throw unauthorized("Sign in again.");
  }

  const claims = JSON.parse(Buffer.from(parts[1], "base64url").toString());
  if (!claims.exp || claims.exp * 1000 < Date.now()) {
    throw unauthorized("Your session has expired. Sign in again.");
  }
  return claims;
}

export const sessionSeconds = () => config.sessionHours * 3600;
