/**
 * Render the motion-graphics scenes to frame sequences, then to MP4.
 *
 * The compositions are deterministic (`seek(t)` is a pure function of time),
 * so frames are grabbed one at a time rather than screen-recorded. Nothing
 * depends on how fast this machine happens to be, and the result is exactly
 * the same on every run.
 *
 * Usage:  node render-motion.mjs [scene ...]
 */
import { chromium } from "playwright";
import { createServer } from "http";
import { readFile } from "fs/promises";
import { mkdirSync, rmSync, existsSync } from "fs";
import { join, dirname, extname } from "path";
import { fileURLToPath } from "url";
import { execFileSync } from "child_process";

const HERE = dirname(fileURLToPath(import.meta.url));
const ROOT = join(HERE, "..");
const MG = join(ROOT, "motion-graphics");
const FRAMES = join(ROOT, "frames");
const OUT = join(ROOT, "recordings");

const FFMPEG = process.env.FFMPEG_BIN
  ?? "/private/tmp/claude-501/-Users-prajwalgulhane-Desktop-Ai-Assist-Evaluation/53857545-5bc7-4003-bd12-e9fa87e77643/scratchpad/ffbin/node_modules/ffmpeg-static/ffmpeg";

const FPS = 30;

const MIME = {
  ".html": "text/html", ".woff2": "font/woff2", ".css": "text/css",
  ".js": "text/javascript", ".png": "image/png", ".svg": "image/svg+xml",
};

/* A static server, because webfonts will not load over file://. */
const server = createServer(async (req, res) => {
  const path = join(MG, decodeURIComponent(req.url.split("?")[0]));
  try {
    const body = await readFile(path);
    res.writeHead(200, { "content-type": MIME[extname(path)] ?? "application/octet-stream" });
    res.end(body);
  } catch {
    res.writeHead(404).end("not found");
  }
});
await new Promise((r) => server.listen(0, "127.0.0.1", r));
const PORT = server.address().port;

const browser = await chromium.launch({ args: ["--hide-scrollbars", "--force-color-profile=srgb"] });
const page = await browser.newPage({
  viewport: { width: 1920, height: 1080 },
  deviceScaleFactor: 1,
});
await page.goto(`http://127.0.0.1:${PORT}/scenes.html`, { waitUntil: "networkidle" });
await page.evaluate(() => window.ready);

const all = await page.evaluate(() => window.sceneList());
const requested = process.argv.slice(2);
const names = requested.length ? requested : Object.keys(all);

for (const name of names) {
  const dur = all[name];
  if (dur === undefined) { console.log(`?? unknown scene: ${name}`); continue; }

  const dir = join(FRAMES, name);
  if (existsSync(dir)) rmSync(dir, { recursive: true });
  mkdirSync(dir, { recursive: true });

  const total = Math.round(dur * FPS);
  process.stdout.write(`\n▶ ${name}  ${dur}s  ${total} frames\n  `);
  await page.evaluate((n) => window.setScene(n), name);

  const t0 = Date.now();
  for (let i = 0; i < total; i += 1) {
    await page.evaluate((t) => window.seek(t), i / FPS);
    await page.screenshot({
      path: join(dir, `f${String(i).padStart(5, "0")}.png`),
      animations: "disabled",
    });
    if (i % 30 === 0) process.stdout.write(".");
  }
  const secs = ((Date.now() - t0) / 1000).toFixed(0);
  process.stdout.write(` ${secs}s\n`);

  // Frames -> a clean H.264 intermediate at the project's frame rate.
  execFileSync(FFMPEG, [
    "-y", "-framerate", String(FPS),
    "-i", join(dir, "f%05d.png"),
    "-c:v", "libx264", "-preset", "slow", "-crf", "16",
    "-pix_fmt", "yuv420p", "-r", String(FPS),
    join(OUT, `mg-${name}.mp4`),
  ], { stdio: ["ignore", "ignore", "pipe"] });
  console.log(`  encoded  mg-${name}.mp4`);
}

await browser.close();
server.close();
console.log("\ndone");
