/**
 * Render the on-screen callouts as transparent PNGs.
 *
 * These are the lower-third captions that explain each feature while the
 * real UI plays underneath. Rendering them as stills with alpha (rather
 * than as animated layers) keeps the edit simple: ffmpeg fades each one in
 * and out over the footage it belongs to.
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
const OUT = join(MG, "captions");
mkdirSync(OUT, { recursive: true });

/** id → [heading, body]. Every claim here is one the app demonstrably makes. */
export const CAPTIONS = {
  "landing-hero":   ["The pitch, in one line", "Upload a paper and a script. The AI reads the handwriting and marks each answer."],
  "landing-why":    ["Why it exists", "Marking a cohort by hand is an evening's work — repeated every assessment."],
  "landing-diff":   ["The difference", "Most tools ask you to trust a number. This one shows you the evidence."],
  "landing-how":    ["Four steps, no setup", "No rubric authoring, no department configuration, no student registry."],

  "login-form":     ["Teacher sign-in", "One kind of account. Data is isolated per college at the service layer and again by row-level security."],

  "upload-mode":    ["One file, or two", "Questions and answers in a single PDF — or the paper and the script separately."],
  "upload-drop":    ["Drag, drop, done", "PDF, JPG or PNG. The uploaded file is stored once and never modified."],
  "upload-title":   ["Name it, optionally", "A title makes the run easy to find again in History."],

  "run-extract":    ["Reading the pages", "Transcription runs in batches so a 58-page booklet stays watchable."],
  "run-grade":      ["Marking each answer", "One question at a time, against the question it belongs to."],
  "run-result":     ["The result", "A total, a percentage, and every question with its own verdict."],

  "evidence-open":  ["It shows its working", "Each point the answer had to make — credited or not."],
  "evidence-quote": ["Quoted, not asserted", "A credited point must quote the student's own words. The schema refuses one that cannot."],

  "bilingual":      ["हिन्दी and English", "Feedback comes back in the language the student actually wrote in."],

  "amend-click":    ["Click any mark to change it", "The teacher's judgement is the one that counts."],
  "amend-saved":    ["Your mark, on the record", "A new evaluation row supersedes the old one. The AI's original is never overwritten."],

  "approve-gate":   ["Nothing is final until you approve", "There is no code path by which a model publishes a result."],
  "approve-done":   ["Approved", "The marks are locked and recorded against the teacher who approved them."],

  "history-list":   ["Everything marked before", "Newest first, with its score and whether a teacher has signed it off."],
  "history-open":   ["Reopen any run", "The questions, the marks and the feedback, exactly as they were left."],

  "mobile":         ["The same product at 390px", "44px touch targets, no horizontal scroll, nothing dropped."],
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
@font-face { font-family: Poppins; font-weight: 600; src: url(fonts/poppins-600.woff2) format("woff2"); font-display: block; }
@font-face { font-family: Inter; font-weight: 100 900; src: url(fonts/inter.woff2) format("woff2"); font-display: block; }
* { margin:0; padding:0; box-sizing:border-box; }
html, body { width:1920px; height:1080px; background:transparent; }
body { font-family: Inter, system-ui, sans-serif; }
/* Bottom-left lower third. Sits over the app's own empty gutter rather
   than over anything a viewer needs to read. */
#c {
  position:absolute; left:84px; bottom:80px; max-width:1180px;
  padding:30px 42px 32px; border-radius:24px;
  background:linear-gradient(135deg, rgba(10,18,38,.93), rgba(17,28,51,.88));
  border:1px solid rgba(157,176,255,.26);
  box-shadow:0 26px 70px -18px rgba(4,8,20,.72);
  border-left:4px solid #4c6cf5;
}
h3 { font-family:Poppins; font-weight:700; font-size:41px; color:#fff;
     letter-spacing:-.02em; line-height:1.12; }
p  { font-size:26px; line-height:1.48; color:rgba(255,255,255,.74); margin-top:13px; }
</style></head><body><div id="c"><h3 id="h"></h3><p id="p"></p></div></body></html>`;
await writeFile(join(MG, "_caption.html"), TEMPLATE);

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1920, height: 1080 } });

await page.goto(`http://127.0.0.1:${PORT}/_caption.html`, { waitUntil: "networkidle" });
await page.evaluate(() => document.fonts.ready);

for (const [id, [head, body]] of Object.entries(CAPTIONS)) {
  await page.evaluate(([h, b]) => {
    document.getElementById("h").textContent = h;
    document.getElementById("p").textContent = b;
  }, [head, body]);
  await page.evaluate(() => document.fonts.ready);
  await page.screenshot({ path: join(OUT, `${id}.png`), omitBackground: true });
  console.log(`  ${id}.png`);
}

await browser.close();
server.close();
console.log("captions done");
