/**
 * Signing in with Google, through Supabase Auth.
 *
 * The browser does the OAuth dance with Supabase and comes back holding a
 * Supabase access token. It then sends that token here, and this module asks
 * Supabase who it belongs to. That round trip is the whole point: a token
 * from a browser is a claim, and the only thing that can turn a claim into
 * an identity is the service that issued it. Nothing here trusts the email
 * the page says it has.
 *
 * Once the identity is confirmed the account is looked up in our own `users`
 * table and our own session token is issued, so there is exactly one kind of
 * session in the application regardless of how someone signed in.
 */
import { config } from "./config.js";
import { AppError } from "./errors.js";

/** Where the browser sends the person to start the Google flow. */
export function authorizeUrl(redirectTo) {
  const url = new URL(`${config.supabaseUrl}/auth/v1/authorize`);
  url.searchParams.set("provider", "google");
  url.searchParams.set("redirect_to", redirectTo);
  return url.toString();
}

export function googleConfigured() {
  return Boolean(config.supabaseUrl && (config.supabaseAnonKey || config.supabaseKey));
}

/**
 * Exchange a Supabase access token for the identity behind it.
 *
 * Returns `{ email, fullName }`, or throws. An unverified address is refused:
 * Google will hand out a token for an address the person has not proven they
 * own, and matching that against a teacher's account would be an account
 * takeover with extra steps.
 */
export async function identityFrom(accessToken) {
  if (!accessToken || typeof accessToken !== "string") {
    throw new AppError(400, "NO_TOKEN", "No Google sign-in token was supplied.");
  }

  const response = await fetch(`${config.supabaseUrl}/auth/v1/user`, {
    headers: {
      apikey: config.supabaseAnonKey || config.supabaseKey,
      Authorization: `Bearer ${accessToken}`,
    },
  });
  if (!response.ok) {
    throw new AppError(401, "GOOGLE_SIGN_IN_FAILED", "That Google sign-in could not be verified. Try again.");
  }

  const identity = await response.json();
  const email = String(identity.email ?? "").trim().toLowerCase();
  if (!email) {
    throw new AppError(401, "GOOGLE_NO_EMAIL", "That Google account exposes no email address.");
  }
  const verified =
    identity.email_confirmed_at || identity.user_metadata?.email_verified !== false;
  if (!verified) {
    throw new AppError(403, "GOOGLE_EMAIL_UNVERIFIED", "That Google address has not been verified.");
  }

  return {
    email,
    fullName:
      identity.user_metadata?.full_name ||
      identity.user_metadata?.name ||
      email.split("@")[0],
  };
}
