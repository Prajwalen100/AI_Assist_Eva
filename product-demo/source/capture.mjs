/**
 * Capture the real application.
 *
 * Drives the running dev stack (API :8000, web :3000) with Playwright and
 * records each workflow as a video plus high-resolution stills. Nothing here
 * fabricates UI: every frame is the actual Next.js app rendering real rows
 * from the local development database.
 *
 * Usage:  node capture.mjs [segment ...]      (no args = every segment)
 */
import { chromium } from "playwright";
import { mkdirSync, existsSync, renameSync, readdirSync } from "fs";
import { join, dirname } from "path";
import { fileURLToPath } from "url";

const HERE = dirname(fileURLToPath(import.meta.url));
const ROOT = join(HERE, "..");
const REC = join(ROOT, "recordings");
const SHOTS = join(ROOT, "assets", "screens");
const WEB = "http://127.0.0.1:3000";

// 1920x1080 native, with the page zoomed so UI text is legible at video
// scale. A teacher's screen at 100% zoom leaves a 900px column of content in
// a 1920px frame and type too small to read on a projector.
const VIEW = { width: 1920, height: 1080 };
const ZOOM = 1.45;

const DEMO = {
  email: "teacher@demo-college.example",
  password: "ChangeMe-Demo-123",
};

for (const dir of [REC, SHOTS]) mkdirSync(dir, { recursive: true });

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

/** Zoom the document without disturbing sticky positioning. */
async function applyZoom(page, zoom = ZOOM) {
  await page.addStyleTag({
    content: `html { zoom: ${zoom}; }
              *, *::before, *::after { scroll-behavior: auto !important; }
              /* The dev-server badge is not part of the product. */
              nextjs-portal, [data-nextjs-toast], #__next-build-watcher,
              [data-next-badge-root], [data-nextjs-dev-tools-button] {
                display: none !important;
              }`,
  });
}

/** A visible cursor, so clicks read on camera. */
async function installCursor(page) {
  await page.addStyleTag({
    content: `
      #demo-cursor {
        position: fixed; left: 0; top: 0; width: 26px; height: 26px;
        margin: -13px 0 0 -13px; border-radius: 9999px; z-index: 2147483647;
        pointer-events: none; background: rgba(76,108,245,0.22);
        border: 2px solid #4c6cf5;
        box-shadow: 0 0 0 6px rgba(76,108,245,0.12), 0 4px 14px rgba(27,43,77,0.3);
        transition: left .32s cubic-bezier(.22,1,.36,1),
                    top .32s cubic-bezier(.22,1,.36,1),
                    transform .18s ease, background .18s ease;
      }
      #demo-cursor.click {
        transform: scale(.62); background: rgba(76,108,245,0.5);
      }
      #demo-ring {
        position: fixed; left: 0; top: 0; width: 26px; height: 26px;
        margin: -13px 0 0 -13px; border-radius: 9999px; z-index: 2147483646;
        pointer-events: none; border: 2px solid #4c6cf5; opacity: 0;
      }
      @keyframes demo-ping {
        from { transform: scale(1); opacity: .85; }
        to   { transform: scale(3.6); opacity: 0; }
      }
      #demo-ring.ping { animation: demo-ping .55s ease-out; }
    `,
  });
  await page.evaluate(() => {
    for (const id of ["demo-cursor", "demo-ring"]) {
      if (!document.getElementById(id)) {
        const el = document.createElement("div");
        el.id = id;
        // Parked off-screen: a dot sitting at 0,0 before the first move
        // reads as a rendering fault.
        el.style.left = "-200px";
        el.style.top = "-200px";
        document.body.appendChild(el);
      }
    }
  });
}

/** Glide the fake cursor to an element's centre (viewport coordinates). */
async function cursorTo(page, locator) {
  const box = await locator.boundingBox();
  if (!box) return null;
  const x = box.x + box.width / 2;
  const y = box.y + box.height / 2;
  await page.evaluate(
    ([x, y]) => {
      for (const id of ["demo-cursor", "demo-ring"]) {
        const el = document.getElementById(id);
        if (el) {
          el.style.left = `${x}px`;
          el.style.top = `${y}px`;
        }
      }
    },
    [x, y],
  );
  await page.mouse.move(x, y);
  await sleep(380);
  return { x, y };
}

/** Cursor press animation plus an expanding ring at the click point. */
async function cursorClick(page, locator, { press = true } = {}) {
  await cursorTo(page, locator);
  await page.evaluate(() => {
    const c = document.getElementById("demo-cursor");
    const r = document.getElementById("demo-ring");
    if (c) c.classList.add("click");
    if (r) {
      r.classList.remove("ping");
      void r.offsetWidth;
      r.classList.add("ping");
    }
  });
  await sleep(150);
  if (press) await locator.click({ force: true });
  await page.evaluate(() => {
    const c = document.getElementById("demo-cursor");
    if (c) c.classList.remove("click");
  });
  await sleep(220);
}

/** Smooth, eased scroll — a jump cut reads as a glitch on video. */
async function glide(page, to, ms = 1800) {
  await page.evaluate(
    async ([to, ms]) => {
      const from = window.scrollY;
      const dist = to - from;
      const t0 = performance.now();
      const ease = (t) => 1 - Math.pow(1 - t, 3);
      await new Promise((done) => {
        function frame(now) {
          const t = Math.min(1, (now - t0) / ms);
          window.scrollTo(0, from + dist * ease(t));
          t < 1 ? requestAnimationFrame(frame) : done();
        }
        requestAnimationFrame(frame);
      });
    },
    [to, ms],
  );
}

async function glideToSelector(page, selector, offset = 90, ms = 1700) {
  const y = await page.evaluate(
    ([sel, off]) => {
      const el = document.querySelector(sel);
      if (!el) return null;
      const z = parseFloat(getComputedStyle(document.documentElement).zoom || 1);
      return el.getBoundingClientRect().top * z + window.scrollY - off;
    },
    [selector, offset],
  );
  if (y !== null) await glide(page, Math.max(0, y), ms);
}

async function shot(page, name) {
  await page.screenshot({ path: join(SHOTS, `${name}.png`) });
  console.log(`    still  ${name}.png`);
}

/** Open a recording context, run `body`, then name the resulting webm. */
async function record(browser, name, body, opts = {}) {
  console.log(`\n▶ ${name}`);
  const dir = join(REC, `_tmp_${name}`);
  mkdirSync(dir, { recursive: true });
  const context = await browser.newContext({
    viewport: opts.viewport ?? VIEW,
    deviceScaleFactor: 1,
    recordVideo: { dir, size: opts.viewport ?? VIEW },
    ...(opts.storageState ? { storageState: opts.storageState } : {}),
  });
  const page = await context.newPage();
  page.on("pageerror", (e) => console.log("    [page error]", e.message));
  let result;
  try {
    result = await body(page, context);
  } finally {
    await page.close();
    await context.close();
  }
  const [file] = readdirSync(dir).filter((f) => f.endsWith(".webm"));
  const target = join(REC, `${name}.webm`);
  if (file) {
    if (existsSync(target)) renameSync(target, `${target}.old`);
    renameSync(join(dir, file), target);
    console.log(`    video  ${name}.webm`);
  }
  return result;
}

/** Sign in through the real form and keep the session for later segments. */
async function signIn(page, { slow = true } = {}) {
  await page.goto(`${WEB}/login`, { waitUntil: "networkidle" });
  await applyZoom(page);
  await installCursor(page);
  await sleep(slow ? 1100 : 300);

  const email = page.getByLabel(/email/i).or(page.locator('input[type="email"]')).first();
  const pass = page.locator('input[type="password"]').first();

  await cursorClick(page, email);
  await email.type(DEMO.email, { delay: slow ? 42 : 8 });
  await sleep(slow ? 420 : 80);
  await cursorClick(page, pass);
  await pass.type(DEMO.password, { delay: slow ? 42 : 8 });
  await sleep(slow ? 520 : 80);

  const submit = page.getByRole("button", { name: /sign in|continue|log in/i }).first();
  await cursorClick(page, submit);
  // The page redirects to "/" and the auth effect forwards to /evaluate;
  // which lands first is a race, so settle it explicitly.
  await sleep(2200);
  if (!/\/evaluate/.test(page.url())) {
    await page.goto(`${WEB}/evaluate`, { waitUntil: "networkidle" });
    await applyZoom(page);
    await installCursor(page);
  }
  await page.waitForLoadState("networkidle");
}

/* ------------------------------------------------------------- segments */

const segments = {};

/** The public homepage, top to bottom. */
segments.landing = (browser) =>
  record(browser, "01-landing", async (page) => {
    await page.goto(WEB, { waitUntil: "networkidle" });
    await applyZoom(page);
    await installCursor(page);
    await sleep(1600);
    await shot(page, "01-landing-hero");

    await glideToSelector(page, "#why", 80, 1900);
    await sleep(1500);
    await shot(page, "02-landing-why");

    await glideToSelector(page, "#different", 60, 2100);
    await sleep(1800);
    await shot(page, "03-landing-different");

    await glideToSelector(page, "#how", 80, 1900);
    await sleep(1600);
    await shot(page, "04-landing-how");

    await glide(page, 999999, 1800);
    await sleep(1400);
    await shot(page, "05-landing-closing");
  });

/** Sign-in, and the session state every later segment reuses. */
segments.login = (browser) =>
  record(browser, "02-login", async (page, context) => {
    await signIn(page);
    await sleep(1200);
    await shot(page, "06-evaluate-empty");
    await context.storageState({ path: join(ROOT, "source", "session.json") });
  });

/** Choosing files: the mode switch, the drop zone, the optional title. */
segments.upload = (browser) =>
  record(
    browser,
    "03-upload",
    async (page) => {
      await page.goto(`${WEB}/evaluate`, { waitUntil: "networkidle" });
      await applyZoom(page);
      await installCursor(page);
      await sleep(1100);

      // Two files, then back to one: the choice is the first thing on screen.
      const two = page.getByRole("button", { name: /two files/i }).first();
      await cursorClick(page, two);
      await sleep(1400);
      await shot(page, "07-upload-two-files");

      const one = page.getByRole("button", { name: /one file/i }).first();
      await cursorClick(page, one);
      await sleep(1100);

      const choose = page.getByRole("button", { name: /choose a file/i }).first();
      await cursorTo(page, choose);
      await sleep(260);
      await page
        .locator('input[type="file"]')
        .first()
        .setInputFiles(join(ROOT, "assets", "bilingual-answer-sheet.png"));
      await sleep(1300);
      await shot(page, "08-upload-file-chosen");

      const title = page.getByPlaceholder(/sociology mid-term/i).first();
      await cursorClick(page, title);
      await title.type("Sociology mid-term — bilingual script", { delay: 46 });
      await sleep(1200);
      await shot(page, "09-upload-ready");
    },
    { storageState: join(ROOT, "source", "session.json") },
  );

/**
 * One real AI run, recorded end to end.
 *
 * This spends provider credit — a two-question bilingual sheet — and is the
 * only segment that does. It is here because the progress bar is a claim
 * about the product that only a genuine run can support.
 */
segments.live = (browser) =>
  record(
    browser,
    "04-live-run",
    async (page) => {
      await page.goto(`${WEB}/evaluate`, { waitUntil: "networkidle" });
      await applyZoom(page);
      await installCursor(page);
      await sleep(900);

      await page
        .locator('input[type="file"]')
        .first()
        .setInputFiles(join(ROOT, "assets", "bilingual-answer-sheet.png"));
      await sleep(800);
      const title = page.getByPlaceholder(/sociology mid-term/i).first();
      await title.fill("Sociology mid-term — bilingual script");
      await sleep(700);

      const go = page.getByRole("button", { name: /^evaluate$/i }).first();
      await cursorClick(page, go);

      // Watch the real bar. Shots at intervals capture both phases.
      const bar = page.getByRole("progressbar");
      await bar.waitFor({ timeout: 60000 }).catch(() => {});
      for (let i = 0; i < 14; i += 1) {
        if (!(await bar.isVisible().catch(() => false))) break;
        await sleep(2000);
        if (i === 1) await shot(page, "10-progress-extract");
        if (i === 6) await shot(page, "11-progress-grade");
      }

      // Results appear in place of the form.
      await page
        .getByRole("button", { name: /approve these marks/i })
        .waitFor({ timeout: 600000 });
      await sleep(1500);
      await shot(page, "12-results-top");
      return await page.evaluate(() => location.href);
    },
    { storageState: join(ROOT, "source", "session.json") },
  );

/**
 * The complete workflow in one unbroken take: upload, the real run, the
 * evidence, the other language, a mark changed by the teacher, approval.
 *
 * It has to be one take because the editable result view exists only in the
 * session that produced it — History renders past runs read-only, so there
 * is no route back to an Approve button. This is the second (and last)
 * segment that spends provider credit, on the same two-question sheet.
 */
segments.workflow = (browser) =>
  record(
    browser,
    "05-workflow-approve",
    async (page) => {
      await page.goto(`${WEB}/evaluate`, { waitUntil: "networkidle" });
      await applyZoom(page);
      await installCursor(page);
      await sleep(900);

      await page
        .locator('input[type="file"]')
        .first()
        .setInputFiles(join(ROOT, "assets", "bilingual-answer-sheet.png"));
      await sleep(700);
      await page
        .getByPlaceholder(/sociology mid-term/i)
        .first()
        .fill("Sociology mid-term — Rahul Verma");
      await sleep(600);

      await cursorClick(page, page.getByRole("button", { name: /^evaluate$/i }).first());

      const approveBtn = page.getByRole("button", { name: /approve these marks/i });
      await approveBtn.waitFor({ timeout: 600000 });
      await sleep(1600);
      await shot(page, "13-workflow-results");

      // --- the evidence behind the mark
      const working = page.getByRole("button", { name: /show the working/i }).first();
      await cursorClick(page, working);
      await sleep(1700);
      await shot(page, "14-workflow-evidence");

      // --- the same feedback in the other language
      const other = page
        .getByRole("button", { name: /read in the other language/i })
        .first();
      if (await other.isVisible().catch(() => false)) {
        await cursorClick(page, other);
        await sleep(1700);
        await shot(page, "15-workflow-other-language");
      }

      // --- the teacher changes a mark; the AI's original stays on record
      await glide(page, 0, 900);
      await sleep(500);
      const markButton = page.locator("button", { hasText: /click to change/i }).first();
      const mark = (await markButton.count())
        ? markButton
        : page.locator('button:has(.tabular-nums)').first();
      await cursorClick(page, mark);
      await sleep(900);
      const field = page.locator('input[inputmode="decimal"]').first();
      await field.fill("");
      await field.type("8", { delay: 180 });
      await sleep(900);
      await shot(page, "16-workflow-editing-mark");
      await cursorClick(page, page.getByRole("button", { name: /^save$/i }).first());
      await sleep(2000);
      await shot(page, "17-workflow-your-mark");

      // --- the gate
      await cursorClick(page, approveBtn.first());
      await sleep(2600);
      await glide(page, 0, 700);
      await sleep(900);
      await shot(page, "18-workflow-approved");
    },
    { storageState: join(ROOT, "source", "session.json") },
  );

/** History: every run this college has marked, and one reopened. */
segments.history = (browser) =>
  record(
    browser,
    "06-history",
    async (page) => {
      await page.goto(`${WEB}/history`, { waitUntil: "networkidle" });
      await applyZoom(page);
      await installCursor(page);
      await sleep(1600);
      await shot(page, "19-history-list");
      await glide(page, 420, 1500);
      await sleep(1200);
      await shot(page, "20-history-scrolled");
      await glide(page, 0, 900);

      const card = page.locator("button:has(h1), button").filter({
        hasText: /\/\s*\d/,
      });
      await cursorClick(page, card.first());
      await sleep(2200);
      await shot(page, "21-history-past-result");
    },
    { storageState: join(ROOT, "source", "session.json") },
  );

/** 390px: the same screens on a phone. */
segments.mobile = (browser) =>
  record(
    browser,
    "06-mobile",
    async (page) => {
      // No zoom at 390px — the layout is already at its intended scale —
      // but the dev badge still has to go.
      await page.goto(WEB, { waitUntil: "networkidle" });
      await applyZoom(page, 1);
      await sleep(1400);
      await shot(page, "22-mobile-landing");
      await glide(page, 900, 1500);
      await sleep(1200);
      await page.goto(`${WEB}/evaluate`, { waitUntil: "networkidle" });
      await applyZoom(page, 1);
      await sleep(1600);
      await shot(page, "23-mobile-evaluate");
      await page.goto(`${WEB}/history`, { waitUntil: "networkidle" });
      await applyZoom(page, 1);
      await sleep(1800);
      await shot(page, "24-mobile-history");
    },
    {
      viewport: { width: 390, height: 844 },
      storageState: join(ROOT, "source", "session.json"),
    },
  );

/* ----------------------------------------------------------------- main */

const requested = process.argv.slice(2);
const names = requested.length ? requested : Object.keys(segments);

const browser = await chromium.launch({
  args: ["--force-device-scale-factor=1", "--hide-scrollbars"],
});
for (const name of names) {
  if (!segments[name]) {
    console.log(`?? unknown segment: ${name}`);
    continue;
  }
  await segments[name](browser);
}
await browser.close();
console.log("\ndone");
