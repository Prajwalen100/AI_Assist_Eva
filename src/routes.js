/**
 * The API. Ten routes, which is the whole product.
 *
 *   POST   /api/auth/register           make an account
 *   POST   /api/auth/login              sign in
 *   GET    /api/auth/me                 who am I, and what may I do
 *   POST   /api/runs                    accept an upload and plan the work
 *   POST   /api/runs/:id/step           advance it by one unit
 *   GET    /api/runs                    what has been marked before
 *   GET    /api/runs/:id                one result
 *   PATCH  /api/questions/:id/mark      change one mark
 *   POST   /api/runs/:id/approve        the teacher signs it off
 *   GET    /api/calibration             what the system has learnt
 *
 * Every handler that touches college data runs inside `tenant()`, so the
 * database enforces the boundary as well as the WHERE clause does.
 */
import { Hono } from "hono";

import * as audit from "./audit.js";
import * as oauth from "./oauth.js";
import * as calibration from "./calibration.js";
import * as results from "./results.js";
import * as runner from "./runner.js";
import { aiConfigured, config, storageConfigured } from "./config.js";
import { anonymous, one, tenant } from "./db.js";
import { AppError, badRequest, conflict, notFound, unauthorized } from "./errors.js";
import { hashPassword, issueToken, readToken, sessionSeconds, verifyPassword } from "./auth.js";

export const api = new Hono();

// ------------------------------------------------------------------ session

/** Loads the signed-in teacher, or refuses. Everything below `/api` except
 *  login and health goes through it. */
async function authenticate(c, next) {
  const header = c.req.header("authorization") ?? "";
  const claims = readToken(header.replace(/^Bearer /i, ""));

  const user = await tenant(claims.college, async (tx) =>
    one(await tx`select id, college_id, email, full_name, can_publish, is_active
                 from users where id = ${claims.sub}`),
  );
  if (!user?.is_active) throw unauthorized("This account is no longer active.");

  c.set("user", user);
  await next();
}

const permissions = (user) => ({
  evaluate: true,
  amend_marks: true,
  approve_results: Boolean(user.can_publish),
});

// Deliberately loose: the address is proved by use, not by a regular
// expression, and the elaborate ones reject real addresses.
const EMAIL = /^[^@\s]+@[^@\s.]+\.[^@\s]+$/;
const MIN_PASSWORD = 10;

/** What every way of signing in hands back, so the browser has one shape. */
const session = (user) => ({
  access_token: issueToken(user),
  token_type: "bearer",
  expires_in_seconds: sessionSeconds(),
  user: publicUser(user),
  permissions: permissions(user),
  ai_configured: aiConfigured(),
});

/**
 * Make an account.
 *
 * Open or closed by SIGNUP_DOMAIN, the same setting that governs Google -
 * one answer to "who may be here", however they arrived. The new account is
 * signed in straight away: asking someone to type the password they just
 * chose proves nothing.
 */
api.post("/auth/register", async (c) => {
  const body = await c.req.json();
  const email = String(body.email ?? "").trim().toLowerCase();
  const password = String(body.password ?? "");
  const fullName = String(body.full_name ?? "").trim();

  if (!EMAIL.test(email)) throw badRequest("That does not look like an email address.");
  if (password.length < MIN_PASSWORD) {
    throw badRequest(`A password needs at least ${MIN_PASSWORD} characters.`);
  }
  if (!fullName) throw badRequest("Please give your name.");

  if (!allowedToSignUp(email)) {
    throw new AppError(
      403,
      "SIGNUP_CLOSED",
      config.signupDomain
        ? `Accounts here are for ${config.signupDomain} addresses.`
        : "This deployment does not take new accounts. Ask whoever runs it to add you.",
    );
  }

  const user = await anonymous(async (sql) =>
    one(
      await sql`
        select * from register_user(
          ${email},
          ${await hashPassword(password)},
          ${fullName},
          ${config.signupCollegeCode || null}
        )
      `,
    ),
  );

  if (!user) throw new AppError(500, "SIGNUP_FAILED", "The account could not be created.");
  // The address was already taken. Say so plainly rather than hand back the
  // account that is already there.
  if (!user.created) {
    throw new AppError(409, "EMAIL_TAKEN", "There is already an account for that address. Sign in instead.");
  }

  await tenant(user.college_id, async (tx) => {
    await tx`update users set last_login_at = now() where id = ${user.id}`;
    await audit.record(tx, {
      collegeId: user.college_id,
      actorId: user.id,
      action: "auth.signup",
      entity: "user",
      entityId: user.id,
      summary: "Created an account",
    });
  });

  return c.json(session(user), 201);
});

api.post("/auth/login", async (c) => {
  const { email, password } = await c.req.json();

  // An email does not say which college it belongs to, so this one lookup runs
  // before a tenant is known - which is exactly what row level security
  // forbids. `user_for_sign_in` is the single, narrow exception the schema
  // defines for it: an exact match on one address, nothing else.
  const user = await anonymous(async (sql) =>
    one(await sql`select * from user_for_sign_in(${String(email ?? "").trim()})`),
  );

  // The same message and roughly the same work for both failure modes, so
  // the response cannot be used to find out who has an account here.
  const correct = await verifyPassword(String(password ?? ""), user?.password_hash ?? "scrypt$x$y");
  if (!user || !correct) throw unauthorized("Incorrect email or password");
  if (!user.is_active) throw unauthorized("This account has been deactivated");

  await tenant(user.college_id, async (tx) => {
    await tx`update users set last_login_at = now() where id = ${user.id}`;
    await audit.record(tx, {
      collegeId: user.college_id,
      actorId: user.id,
      action: "auth.login",
      entity: "user",
      entityId: user.id,
      summary: "Signed in",
    });
  });

  return c.json(session(user));
});

const publicUser = (user) => ({
  id: user.id,
  email: user.email,
  full_name: user.full_name,
  college_id: user.college_id,
  can_publish: user.can_publish,
});

/**
 * Start the Google flow.
 *
 * A redirect rather than a URL the page builds for itself, so the Supabase
 * project URL and the exact parameters stay on the server and there is one
 * place to change them. The browser comes back to the site root with a
 * Supabase token in the fragment, which the page hands to /auth/google.
 */
api.get("/auth/google/start", (c) => {
  if (!oauth.googleConfigured()) {
    throw new AppError(503, "GOOGLE_NOT_CONFIGURED", "Google sign-in is not configured.");
  }
  return c.redirect(oauth.authorizeUrl(`${publicOrigin(c)}/`));
});

/**
 * The address the browser used to reach us.
 *
 * Behind a reverse proxy - which is how cPanel, Plesk and most shared hosts
 * serve a Node application - Apache terminates TLS and forwards plain HTTP,
 * so the request this process sees says `http://` and sometimes `127.0.0.1`.
 * Sending Google back to that address fails, and on a public site it would
 * be sending someone back over an unencrypted hop. In order: what the
 * operator configured, what the proxy says the browser asked for, and only
 * then what the socket says.
 */
function publicOrigin(c) {
  if (config.publicUrl) return config.publicUrl;

  const url = new URL(c.req.url);
  // Either header may carry a list when there is more than one proxy; the
  // client's own value is the first.
  const first = (name) => (c.req.header(name) ?? "").split(",")[0].trim();
  const host = first("x-forwarded-host") || url.host;
  const proto = first("x-forwarded-proto") || url.protocol.replace(":", "");
  return `${proto}://${host}`;
}

/**
 * Sign in with Google.
 *
 * The browser has already completed the OAuth flow with Supabase and arrives
 * holding a Supabase token; this confirms with Supabase who it belongs to,
 * then issues one of our own sessions. An address with no account here gets
 * one on the spot when sign-up is open - see `signupDomain` in config.js -
 * and is refused otherwise.
 */
api.post("/auth/google", async (c) => {
  const { access_token } = await c.req.json();
  const identity = await oauth.identityFrom(access_token);

  let user = await anonymous(async (sql) =>
    one(await sql`select * from user_for_sign_in(${identity.email})`),
  );

  // First time through: make the account, so a new teacher does not have to
  // be added by hand before they can mark anything.
  let signedUp = false;
  if (!user && allowedToSignUp(identity.email)) {
    user = await provision(identity);
    signedUp = Boolean(user);
  }

  if (!user) {
    throw new AppError(
      403,
      "NO_ACCOUNT",
      `There is no account for ${identity.email} here. Ask whoever runs this deployment to add you.`,
    );
  }
  if (!user.is_active) throw unauthorized("This account has been deactivated");

  await tenant(user.college_id, async (tx) => {
    await tx`update users set last_login_at = now() where id = ${user.id}`;
    await audit.record(tx, {
      collegeId: user.college_id,
      actorId: user.id,
      action: signedUp ? "auth.signup.google" : "auth.login.google",
      entity: "user",
      entityId: user.id,
      summary: signedUp ? "Created an account with Google" : "Signed in with Google",
    });
  });

  return c.json(session(user));
});

/**
 * Whether this address may make itself an account.
 *
 * SIGNUP_DOMAIN unset closes sign-up altogether; "*" opens it to any address
 * Google has verified; anything else admits that one domain, so a school can
 * let its own staff in without letting the world in.
 */
function allowedToSignUp(email) {
  if (!config.signupDomain) return false;
  if (config.signupDomain === "*") return true;
  return (email.split("@")[1] ?? "") === config.signupDomain;
}

/**
 * Create an account for a verified Google address.
 *
 * The work happens in one database function because it has to run before any
 * tenant is known - the row-level-security policies have nothing to compare
 * against yet - and because the workspace and its first user have to appear
 * together or not at all. With SIGNUP_COLLEGE_CODE set everyone joins that
 * one workspace and shares its history; without it each person gets their
 * own, which is what you want when anyone may sign up.
 */
async function provision(identity) {
  return anonymous(async (sql) =>
    one(
      await sql`
        select * from register_google_user(
          ${identity.email},
          ${identity.fullName},
          ${config.signupCollegeCode || null}
        )
      `,
    ),
  );
}

api.use("/auth/me", authenticate);
api.get("/auth/me", async (c) => {
  const user = c.get("user");
  const college = await tenant(user.college_id, async (tx) =>
    one(await tx`select id, name, code from colleges where id = ${user.college_id}`),
  );
  return c.json({
    user: publicUser(user),
    college,
    permissions: permissions(user),
    ai_configured: aiConfigured(),
  });
});

// --------------------------------------------------------------------- work

api.use("/runs", authenticate);
api.use("/runs/*", authenticate);
api.use("/questions/*", authenticate);
api.use("/calibration", authenticate);

/** Read an uploaded part into memory. Bounded by MAX_UPLOAD_MB before any of
 *  it is stored, so a mis-upload cannot fill the instance. */
async function uploaded(value) {
  if (!value || typeof value === "string") return null;
  const bytes = Buffer.from(await value.arrayBuffer());
  if (bytes.length > config.uploads.maxBytes) {
    throw badRequest(`${value.name} is larger than ${Math.round(config.uploads.maxBytes / 1048576)} MB.`);
  }
  return { name: value.name || "upload", type: value.type || "application/octet-stream", bytes };
}

/**
 * Accept the upload and plan the work. Makes no model calls, so it returns at
 * once however long the document is; the browser then drives /step.
 */
api.post("/runs", async (c) => {
  const user = c.get("user");
  const form = await c.req.formData();
  const combined = form.get("combined") === "true";

  const answers = await uploaded(form.get("answer_sheet"));
  if (!answers) throw badRequest("No answer sheet was uploaded.");
  const questions = combined ? null : await uploaded(form.get("question_paper"));

  const progress = await tenant(user.college_id, (tx) =>
    runner.start(tx, { user, answers, questions, combined, title: form.get("title") }),
  );
  return c.json(progress);
});

/**
 * Advance a run by one unit of work.
 *
 * Kept small on purpose: one batch of pages, or one question. A 58-page
 * booklet is half an hour of model time, and as one request it would hold a
 * connection open with nothing to show and lose everything to a timeout.
 */
api.post("/runs/:id/step", async (c) => {
  const user = c.get("user");
  const progress = await tenant(user.college_id, async (tx) => {
    const run = one(await tx`select * from runs where id = ${c.req.param("id")} for update`);
    if (!run) throw notFound("No run in progress for this evaluation");
    if (run.status === "failed") {
      throw new AppError(409, "RUN_FAILED", "This run could not be completed. Start it again.");
    }
    return runner.step(tx, run, user);
  });
  return c.json(progress);
});

api.get("/runs", async (c) => {
  const user = c.get("user");
  const page = Math.max(1, Number(c.req.query("page") ?? 1));
  const pageSize = Math.min(100, Math.max(1, Number(c.req.query("page_size") ?? 20)));
  return c.json(await tenant(user.college_id, (tx) => results.history(tx, user.college_id, page, pageSize)));
});

api.get("/runs/:id", async (c) => {
  const user = c.get("user");
  const found = await tenant(user.college_id, (tx) => results.result(tx, c.req.param("id")));
  if (!found) throw notFound();
  return c.json(found);
});

/**
 * Change one mark.
 *
 * Writes a NEW evaluation row and supersedes the old one. The model's
 * original proposal stays on record, so "what did the AI say before the
 * teacher changed it?" is always answerable - and that record is what the
 * calibration loop learns this examiner's standard from.
 */
api.patch("/questions/:id/mark", async (c) => {
  const user = c.get("user");
  const body = await c.req.json();
  const awarded = Number(body.awarded_marks);

  const updated = await tenant(user.college_id, async (tx) => {
    const question = one(await tx`
      select q.*, r.status as run_status
      from questions q join runs r on r.id = q.run_id
      where q.id = ${c.req.param("id")}
    `);
    if (!question) throw notFound("Answer not found");

    const maximum = Number(question.maximum_marks);
    if (!Number.isFinite(awarded) || awarded < 0 || awarded > maximum) {
      throw badRequest(`Marks must be between 0 and ${maximum}.`, { maximum_marks: maximum });
    }
    if (question.run_status === "approved") {
      throw conflict("This result has been approved. Marks can no longer be changed.");
    }

    const previous = one(await tx`
      select * from evaluations where question_id = ${question.id} and is_current
    `);
    // Clear the old flag first: one current mark per question is a unique
    // index, so this is the database's rule, not a convention.
    if (previous) {
      await tx`update evaluations set is_current = false where id = ${previous.id}`;
    }

    const [created] = await tx`
      insert into evaluations ${tx({
        college_id: question.college_id,
        run_id: question.run_id,
        question_id: question.id,
        created_by: user.id,
        attempt: (previous?.attempt ?? 0) + 1,
        source: "teacher",
        status: "completed",
        is_current: true,
        awarded_marks: Math.round(awarded * 100) / 100,
        maximum_marks: question.maximum_marks,
        feedback_hindi: String(body.feedback ?? "").slice(0, 3000),
        feedback_english: "",
        needs_review: false,
        model_id: previous?.model_id ?? null,
        supersedes_id: previous?.id ?? null,
      })}
      returning id
    `;

    await audit.record(tx, {
      collegeId: question.college_id,
      actorId: user.id,
      action: "mark.amended",
      entity: "evaluation",
      entityId: created.id,
      summary: `Q${question.number}: ${previous?.awarded_marks ?? "-"} → ${awarded}`,
      before: { awarded_marks: previous?.awarded_marks ?? null },
      after: { awarded_marks: awarded },
    });

    return results.result(tx, question.run_id);
  });
  return c.json(updated);
});

/** The gate. Nothing about a result is final until a human presses this. */
api.post("/runs/:id/approve", async (c) => {
  const user = c.get("user");
  if (!user.can_publish) {
    throw new AppError(403, "NOT_PERMITTED", "This account cannot approve results.");
  }

  const approved = await tenant(user.college_id, async (tx) => {
    const run = one(await tx`select * from runs where id = ${c.req.param("id")} for update`);
    if (!run) throw notFound("Nothing to approve");
    if (run.status === "approved") return results.result(tx, run.id);
    if (run.status !== "evaluated") {
      throw conflict("This evaluation is not finished yet.");
    }

    await tx`
      update runs set status = 'approved', approved_by = ${user.id}, approved_at = now()
      where id = ${run.id}
    `;
    await audit.record(tx, {
      collegeId: run.college_id,
      actorId: user.id,
      action: "run.approved",
      entity: "run",
      entityId: run.id,
      summary: `Approved marks for ${run.title}`,
    });
    return results.result(tx, run.id);
  });
  return c.json(approved);
});

/**
 * What the system has learnt from this teacher's corrections.
 *
 * Shows the measurement, not a claim. If agreement has not improved, it says
 * so: a loop nobody can check is a loop that can quietly get worse.
 */
api.get("/calibration", async (c) => {
  const user = c.get("user");
  return c.json(await tenant(user.college_id, (tx) => calibration.status(tx, user.college_id)));
});

// ------------------------------------------------------------------- health

api.get("/health", (c) =>
  c.json({
    status: "ok",
    ai_configured: aiConfigured(),
    storage_configured: storageConfigured(),
    google_sign_in: oauth.googleConfigured(),
    // So the sign-in screen only offers a form that will work.
    signup_open: Boolean(config.signupDomain),
    signup_domain: config.signupDomain === "*" ? null : config.signupDomain || null,
  }),
);
