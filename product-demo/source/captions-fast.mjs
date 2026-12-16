/**
 * Callouts for the 1:30 cut.
 *
 * The long cut gives each caption three to four seconds, so it can afford a
 * heading and a sentence. At this pace a shot is on screen for barely two,
 * which is one short line — anything more is text nobody finishes reading.
 * So these are headings only, set larger, in a tighter pill.
 */
import { chromium } from "playwright";
import { createServer } from "http";
import { readFile, writeFile } from "fs/promises";
import { mkdirSync } from "fs";
import { join, dirname, extname } from "path";
import { fileURLToPath } from "url";

const HERE = dirname(fileURLToPath(import.meta.url));
const ROOT = join(HERE, "..");
const MG = join(ROOT, "motion-graphics");
const OUT = join(MG, "captions-fast");
mkdirSync(OUT, { recursive: true });

/** id → one line. Same claims as the long cut, compressed. */
export const CAPTIONS = {
  "landing-hero":   "Mark a paper in minutes",
  "landing-why":    "Marking doesn’t scale",
  "landing-diff":   "Evidence, not just a number",
  "landing-how":    "Four steps, no setup",

  "login-form":     "Teacher sign-in · isolated per college",

  "upload-mode":    "One file, or two",
  "upload-drop":    "PDF, JPG or PNG — never modified",
  "upload-title":   "Name the run",

  "run-extract":    "Reading the pages",
  "run-grade":      "Marking each answer · shown at 14×",
  "run-result":     "Total, percentage, every verdict",

  "evidence-open":  "It shows its working",
  "evidence-quote": "Quoted, not asserted",

  "bilingual":      "हिन्दी and English, equally",

  "amend-click":    "Click any mark to change it",
  "amend-saved":    "Your mark — the AI’s stays on record",

  "approve-gate":   "Nothing is final until you approve",

  "history-list":   "Every run, kept",
  "history-open":   "Reopen any run",

  "mobile":         "The same product at 390px",
};

const MIME = { ".html": "text/html; charset=utf-8", ".woff2": "font/woff2" };
const server = createServer(async (req, res) => {
  try {
    const p = join(MG, decodeURIComponent(req.url.split("?")[0]));
    res.writeHead(200, { "content-type": MIME[extname(p)] ?? "application/octet-stream" });
    res.end(await readFile(p));
  } catch { res.writeHead(404).end(); }
});
await new Promise((r) => server.listen(0, "127.0.0.1", r));
const PORT = server.address().port;

const TEMPLATE = `<!doctype html><html><head><meta charset="utf-8"><style>
@font-face { font-family: Poppins; font-weight: 700; src: url(fonts/poppins-700.woff2) format("woff2"); font-display: block; }
@font-face { font-family: Inter; font-weight: 100 900; src: url(fonts/inter.woff2) format("woff2"); font-display: block; }
* { margin:0; padding:0; box-sizing:border-box; }
html, body { width:1920px; height:1080px; background:transparent; }
body { font-family: Inter, system-ui, sans-serif; }
#c {
  position:absolute; left:84px; bottom:84px; max-width:1500px;
  padding:24px 40px 26px; border-radius:20px;
  background:linear-gradient(135deg, rgba(10,18,38,.94), rgba(17,28,51,.90));
  border:1px solid rgba(157,176,255,.28);
  box-shadow:0 24px 64px -16px rgba(4,8,20,.74);
  border-left:5px solid #4c6cf5;
  display:flex; align-items:center; gap:20px;
}
/* A brand dot gives the eye somewhere to land in the half-second before
   the words register. */
#d { width:13px; height:13px; border-radius:50%; background:#4c6cf5;
     box-shadow:0 0 0 6px rgba(76,108,245,.18); flex:0 0 auto; }
h3 { font-family:Poppins; font-weight:700; font-size:50px; color:#fff;
     letter-spacing:-.022em; line-height:1.1; white-space:nowrap; }
</style></head><body><div id="c"><span id="d"></span><h3 id="h"></h3></div></body></html>`;
await writeFile(join(MG, "_caption_fast.html"), TEMPLATE);

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1920, height: 1080 } });
await page.goto(`http://127.0.0.1:${PORT}/_caption_fast.html`, { waitUntil: "networkidle" });
await page.evaluate(() => document.fonts.ready);

for (const [id, line] of Object.entries(CAPTIONS)) {
  await page.evaluate((t) => { document.getElementById("h").textContent = t; }, line);
  await page.evaluate(() => document.fonts.ready);
  await page.screenshot({ path: join(OUT, `${id}.png`), omitBackground: true });
  console.log(`  ${id}.png`);
}

await browser.close();
server.close();
console.log("fast captions done");
