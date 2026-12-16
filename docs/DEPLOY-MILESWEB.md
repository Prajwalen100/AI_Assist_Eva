# Deploying on MilesWeb (cPanel + Node.js)

MilesWeb's Node plans run the application under **Phusion Passenger**, through
cPanel's *Setup Node.js App*. That means no `npm start`, no `--env-file`, no
long-running shell: you give the panel a folder, a startup file and a set of
variables, and it runs the process for you. Everything in this repository is
already arranged for that.

You need a plan with **Node.js support** — a plain shared-hosting plan that
only serves PHP cannot run this. Ask support to confirm **Node 20 or newer**
and **outbound HTTPS** before you buy: the application talks to Supabase and
to DeepSeek, and some shared plans block outgoing connections.

---

## 1. Get the code onto the server

**With Git (cPanel → Git Version Control):**

- Clone URL: `https://github.com/Prajwalen100/AI_Assist_Eva.git`
- Repository path: `/home/<cpanel-user>/evalu`

**Without Git:** download the ZIP from GitHub, upload it in File Manager and
extract it to `/home/<cpanel-user>/evalu`.

Do **not** upload `node_modules`. The panel installs dependencies itself, and
`mupdf` ships a compiled WebAssembly file that must match the server's Node.

## 2. Create the Node application

cPanel → **Setup Node.js App** → **Create Application**:

| Field | Value |
| ----- | ----- |
| Node.js version | 20 or newer |
| Application mode | Production |
| Application root | `evalu` |
| Application URL | your domain or subdomain |
| Application startup file | `app.js` |

Leave the port alone. Passenger assigns one and replaces Node's `listen()`,
so whatever the application asks for is ignored.

> If the panel reports `ERR_REQUIRE_ESM`, its Node is older than 20.19.
> Change the startup file to **`app.cjs`**, which loads the same code the
> other way round. If that also fails, the Node version is too old: raise it.

## 3. Add the environment variables

Still in *Setup Node.js App*, add each one under **Environment variables**.
These live in the panel, not in a file, which is where secrets belong on a
shared host. Take the values from your `.env`:

| Variable | Notes |
| -------- | ----- |
| `DATABASE_URL` | Supabase **session** pooler, port **5432** — not 6543 |
| `SECRET_KEY` | any long random string; changing it signs everyone out |
| `DEEPSEEK_API_KEY` | without it the app runs and marks nothing |
| `SUPABASE_URL` | `https://<ref>.supabase.co` |
| `SUPABASE_SERVICE_ROLE_KEY` | server-side only; never reaches a browser |
| `SUPABASE_ANON_KEY` | needed for Google sign-in |
| `STORAGE_BUCKET` | `answer-sheets` |
| `PUBLIC_URL` | `https://your-domain` — **see below** |
| `NODE_ENV` | `production` |
| `NODE_OPTIONS` | `--max-old-space-size=320` |
| `SIGNUP_DOMAIN` | `*` for open sign-up, or your college's domain |

`PUBLIC_URL` matters here. Apache terminates TLS and forwards plain HTTP to
the application, so without it the Google sign-in redirect is built from what
the socket says — `http://`, sometimes `127.0.0.1` — and the round trip
fails. The application reads `X-Forwarded-Proto` and `X-Forwarded-Host` when
they are present, but setting `PUBLIC_URL` removes the guesswork.

A `.env` file in the application root is read too, if you would rather keep
them there. Panel variables win over it, so a forgotten `.env` can never
override what you just set.

## 4. Install and start

In *Setup Node.js App*: **Run NPM Install**, then **Restart**.

Nothing compiles. Every dependency is pure JavaScript or WebAssembly, so
there is no `node-gyp`, no build toolchain and no native module to go wrong
on a host you do not control.

From then on, to pick up new code: `git pull` (or re-upload), then **Restart**
— or from SSH, `touch ~/evalu/tmp/restart.txt`, which is Passenger's signal.

## 5. Check it

```
https://your-domain/api/health
```

```json
{ "status": "ok", "ai_configured": true, "storage_configured": true,
  "google_sign_in": true, "signup_open": true }
```

Any `false` means that variable did not reach the process. Fix it in the
panel and Restart — the values are read once, at boot.

Then add your site to **Supabase → Authentication → URL Configuration →
Redirect URLs**:

```
https://your-domain/**
```

## 6. Before real students

Connect as the restricted role, not as `postgres`. The `postgres` role carries
`BYPASSRLS`, and with it every tenancy policy in `db/schema.sql` is inert —
one workspace could read another's scripts. Set a password for `evalu_app` in
Supabase (Database → Roles) and put that user in `DATABASE_URL`.

---

## What to expect from the host

**Memory.** About 80 MB idle, around 130 MB while rasterising a PDF. Comfortable
on a 512 MB allowance; `--max-old-space-size=320` keeps Node from growing into
a limit it cannot see.

**Request length.** A booklet is marked one question per request, each taking
roughly 20–40 seconds. If the panel's proxy timeout is shorter than 60
seconds, marking will fail part-way through — ask support to raise it.

**Upload size.** The application accepts 25 MB. If Apache or LiteSpeed caps
the request body lower, large PDFs are rejected before Node sees them; ask
support for the limit, or lower `MAX_UPLOAD_MB` to match it.

**Idle shutdown.** Passenger stops an application nobody has used and starts it
again on the next request, which costs about a second. Nothing is lost: all
state is in Supabase, and a half-finished run resumes where it stopped.

**Sleeping Supabase project.** A free Supabase project pauses after a week of
inactivity and the application cannot reach it until you resume it from the
Supabase dashboard.
