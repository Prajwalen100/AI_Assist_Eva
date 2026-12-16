/**
 * The edit.
 *
 * Takes the motion-graphics renders and the real screen recordings, cuts
 * them to the storyboard, burns in the callouts, cross-fades the whole
 * thing together, scores it, and writes final-product-demo.mp4.
 *
 * Three stages, each resumable:
 *   1. shots  — every clip normalised to 1920x1080 / 30fps with its captions
 *   2. reel   — one xfade chain over all shots
 *   3. final  — score + UI sound effects mixed and muxed
 *
 * Usage:  node assemble.mjs [shots|reel|audio|final|all]
 */
import { execFileSync } from "child_process";
import { mkdirSync, existsSync, writeFileSync } from "fs";
import { join, dirname } from "path";
import { fileURLToPath } from "url";

const HERE = dirname(fileURLToPath(import.meta.url));
const ROOT = join(HERE, "..");
const REC = join(ROOT, "recordings");
/* Two cuts from the same material:
     full  2:47 — room to read a sentence per feature
     fast  1:30 — same feature list, one line per shot        (--fast) */
const FAST = process.argv.includes("--fast");
const CAP = join(ROOT, "motion-graphics", FAST ? "captions-fast" : "captions");
const SHOTS = join(ROOT, "frames", FAST ? "shots-fast" : "shots");
const AUDIO = join(ROOT, "audio", ...(FAST ? ["fast"] : []));
const BIN = "/private/tmp/claude-501/-Users-prajwalgulhane-Desktop-Ai-Assist-Evaluation/53857545-5bc7-4003-bd12-e9fa87e77643/scratchpad/ffbin/node_modules";
const FFMPEG = process.env.FFMPEG_BIN ?? join(BIN, "ffmpeg-static", "ffmpeg");
const FFPROBE = process.env.FFPROBE_BIN ?? join(BIN, "ffprobe-static", "bin", "darwin", "arm64", "ffprobe");

const FPS = 30;
const XF = FAST ? 0.30 : 0.45;   // cross-fade length between shots
const PY = "/Users/prajwalgulhane/Desktop/Ai Assist Evaluation/.venv/bin/python";

for (const d of [SHOTS, AUDIO]) mkdirSync(d, { recursive: true });

const ff = (args, label) => {
  try {
    execFileSync(FFMPEG, ["-y", "-hide_banner", "-loglevel", "error", ...args],
      { stdio: ["ignore", "ignore", "pipe"], maxBuffer: 1 << 26 });
  } catch (e) {
    console.error(`\n!! ffmpeg failed: ${label}\n${e.stderr?.toString().slice(-2500)}`);
    throw e;
  }
};
const probe = (f) => parseFloat(execFileSync(FFPROBE,
  ["-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", f]).toString().trim());

/* =======================================================================
   The storyboard, as data.

   `src`      file in recordings/
   `in`,`out` source timecodes in seconds (omit for the whole clip)
   `speed`    output duration multiplier: 0.8 plays slower, 8 is fast-forward
   `push`     slow zoom-in, for shots whose content is otherwise still
   `caps`     [captionId, startInShot, durationInShot]
   ======================================================================= */
const EDIT = [
  { id: "s01-intro",    src: "mg-intro.mp4" },
  { id: "s02-problem",  src: "mg-problem.mp4" },

  // Scene 3 — the product's own homepage, scrolled top to bottom.
  { id: "s03-landing",  src: "01-landing.webm", in: 0.95, out: 14.2, speed: 0.85,
    caps: [["landing-hero", 0.3, 3.4], ["landing-why", 3.9, 3.3],
           ["landing-diff", 7.6, 3.6], ["landing-how", 11.6, 3.6]] },

  // Chapter 1 — sign in
  { id: "s04-t1",       src: "mg-t1.mp4" },
  { id: "s05-login",    src: "02-login.webm", in: 1.0, out: 7.2, speed: 0.92,
    caps: [["login-form", 0.5, 5.4]] },

  // Chapter 2 — the upload
  { id: "s06-t2",       src: "mg-t2.mp4" },
  { id: "s07-mode",     src: "03-upload.webm", in: 1.0, out: 5.6,
    caps: [["upload-mode", 0.3, 3.9]] },
  { id: "s08-drop",     src: "03-upload.webm", in: 5.6, out: 8.5, speed: 0.78,
    caps: [["upload-drop", 0.2, 3.3]] },
  { id: "s09-title",    src: "03-upload.webm", in: 8.5, out: 12.9,
    caps: [["upload-title", 0.3, 3.8]] },

  // Chapter 3 — the run. One continuous real evaluation.
  { id: "s10-t3",       src: "mg-t3.mp4" },
  { id: "s11-extract",  src: "05-workflow-approve.webm", in: 5.4, out: 11.2,
    caps: [["run-extract", 0.4, 5.0]] },
  { id: "s12-grade",    src: "05-workflow-approve.webm", in: 11.2, out: 51.5, speed: 8,
    caps: [["run-grade", 0.2, 4.6]] },

  // Chapter 4 — the evidence
  { id: "s13-t4",       src: "mg-t4.mp4" },
  { id: "s14-result",   src: "05-workflow-approve.webm", in: 53.3, out: 56.7, speed: 0.8,
    push: 1.05, caps: [["run-result", 0.3, 3.7]] },
  { id: "s15-evidence", src: "05-workflow-approve.webm", in: 56.7, out: 59.0, speed: 0.58,
    caps: [["evidence-open", 0.3, 3.5]] },
  { id: "s16-quote",    src: "05-workflow-approve.webm", in: 58.2, out: 59.2, speed: 0.3,
    push: 1.08, caps: [["evidence-quote", 0.2, 3.0]] },

  // Chapter 5 — both languages
  { id: "s17-t5",       src: "mg-t5.mp4" },
  { id: "s18-hindi",    src: "05-workflow-approve.webm", in: 59.2, out: 62.4, speed: 0.8,
    caps: [["bilingual", 0.3, 3.5]] },

  // Chapter 6 — the teacher's judgement
  { id: "s19-t6",       src: "mg-t6.mp4" },
  { id: "s20-amend",    src: "05-workflow-approve.webm", in: 62.4, out: 66.3, speed: 0.85,
    caps: [["amend-click", 0.3, 4.0]] },
  { id: "s21-saved",    src: "05-workflow-approve.webm", in: 66.1, out: 68.1, speed: 0.55,
    push: 1.05, caps: [["amend-saved", 0.3, 3.2]] },

  // Chapter 7 — the gate
  { id: "s22-t7",       src: "mg-t7.mp4" },
  { id: "s23-approve",  src: "05-workflow-approve.webm", in: 70.5, out: 73.2, speed: 0.6,
    caps: [["approve-gate", 0.2, 2.0], ["approve-done", 2.3, 2.1]] },

  // Chapter 8 — history
  { id: "s24-t8",       src: "mg-t8.mp4" },
  { id: "s25-hist",     src: "06-history.webm", in: 1.0, out: 5.1,
    caps: [["history-list", 0.3, 3.6]] },
  { id: "s26-past",     src: "06-history.webm", in: 6.0, out: 9.2, speed: 0.85,
    push: 1.05, caps: [["history-open", 0.3, 3.3]] },

  // Chapter 9 — the phone
  { id: "s27-t9",       src: "mg-t9.mp4" },
  { id: "s28-mobile",   src: "06-mobile.webm", in: 0.8, out: 9.2, phone: true,
    caps: [["mobile", 0.4, 4.2]] },

  // Scene 5 and 6
  { id: "s29-workflow", src: "mg-workflow.mp4" },
  { id: "s30-closing",  src: "mg-closing.mp4" },
];

/* =======================================================================
   The 1:30 cut.

   Same thirty-odd features, same real footage, nothing dropped — the time
   comes out of the motion graphics (which carry no product information)
   and out of the dwell on each screen. Chapter cards fall from 3.0s to
   1.3s; the problem scene is split so the three costs and the turn can be
   trimmed at different rates instead of uniformly sped up into
   illegibility.
   ======================================================================= */
const EDIT_FAST = [
  { id: "f01-intro",    src: "mg-intro.mp4", in: 0.4, out: 9.4, speed: 1.5 },
  { id: "f02-problem",  src: "mg-problem.mp4", in: 0.0, out: 6.2, speed: 1.48 },
  { id: "f03-turn",     src: "mg-problem.mp4", in: 11.8, out: 17.2, speed: 1.64 },

  { id: "f04-landing",  src: "01-landing.webm", in: 1.0, out: 14.0, speed: 1.53,
    caps: [["landing-hero", 0.15, 1.95], ["landing-why", 2.2, 1.9],
           ["landing-diff", 4.3, 2.0], ["landing-how", 6.5, 1.9]] },

  { id: "f05-t1",       src: "mg-t1.mp4", in: 0.1, out: 2.9, speed: 2.15 },
  { id: "f06-login",    src: "02-login.webm", in: 1.0, out: 7.2, speed: 1.94,
    caps: [["login-form", 0.2, 2.6]] },

  { id: "f07-t2",       src: "mg-t2.mp4", in: 0.1, out: 2.9, speed: 2.15 },
  { id: "f08-mode",     src: "03-upload.webm", in: 1.0, out: 5.6, speed: 1.64,
    caps: [["upload-mode", 0.15, 2.3]] },
  { id: "f09-drop",     src: "03-upload.webm", in: 5.6, out: 8.5, speed: 1.21,
    caps: [["upload-drop", 0.15, 1.95]] },
  { id: "f10-title",    src: "03-upload.webm", in: 8.5, out: 12.9, speed: 1.83,
    caps: [["upload-title", 0.15, 1.95]] },

  { id: "f11-t3",       src: "mg-t3.mp4", in: 0.1, out: 2.9, speed: 2.15 },
  { id: "f12-extract",  src: "05-workflow-approve.webm", in: 5.4, out: 11.2, speed: 1.81,
    caps: [["run-extract", 0.15, 2.7]] },
  { id: "f13-grade",    src: "05-workflow-approve.webm", in: 11.2, out: 51.5, speed: 14.4,
    caps: [["run-grade", 0.1, 2.5]] },

  { id: "f14-t4",       src: "mg-t4.mp4", in: 0.1, out: 2.9, speed: 2.15 },
  { id: "f15-result",   src: "05-workflow-approve.webm", in: 53.3, out: 56.7, speed: 1.21,
    push: 1.04, caps: [["run-result", 0.15, 2.4]] },
  { id: "f16-evidence", src: "05-workflow-approve.webm", in: 56.7, out: 59.0, speed: 0.82,
    caps: [["evidence-open", 0.15, 2.4]] },
  { id: "f17-quote",    src: "05-workflow-approve.webm", in: 58.2, out: 59.2, speed: 0.42,
    push: 1.06, caps: [["evidence-quote", 0.12, 2.0]] },

  { id: "f18-t5",       src: "mg-t5.mp4", in: 0.1, out: 2.9, speed: 2.15 },
  { id: "f19-hindi",    src: "05-workflow-approve.webm", in: 59.2, out: 62.4, speed: 1.14,
    caps: [["bilingual", 0.15, 2.4]] },

  { id: "f20-t6",       src: "mg-t6.mp4", in: 0.1, out: 2.9, speed: 2.15 },
  { id: "f21-amend",    src: "05-workflow-approve.webm", in: 62.4, out: 66.3, speed: 1.22,
    caps: [["amend-click", 0.15, 2.8]] },
  { id: "f22-saved",    src: "05-workflow-approve.webm", in: 66.1, out: 68.1, speed: 0.77,
    push: 1.04, caps: [["amend-saved", 0.15, 2.2]] },

  { id: "f23-t7",       src: "mg-t7.mp4", in: 0.1, out: 2.9, speed: 2.15 },
  { id: "f24-approve",  src: "05-workflow-approve.webm", in: 70.5, out: 73.2, speed: 0.79,
    caps: [["approve-gate", 0.15, 3.0]] },

  { id: "f25-t8",       src: "mg-t8.mp4", in: 0.1, out: 2.9, speed: 2.15 },
  { id: "f26-hist",     src: "06-history.webm", in: 1.0, out: 5.1, speed: 1.46,
    caps: [["history-list", 0.15, 2.4]] },
  { id: "f27-past",     src: "06-history.webm", in: 6.0, out: 9.2, speed: 1.23,
    push: 1.04, caps: [["history-open", 0.15, 2.2]] },

  { id: "f28-t9",       src: "mg-t9.mp4", in: 0.1, out: 2.9, speed: 2.15 },
  { id: "f29-mobile",   src: "06-mobile.webm", in: 0.8, out: 9.2, speed: 1.87, phone: true,
    caps: [["mobile", 0.2, 3.6]] },

  { id: "f30-workflow", src: "mg-workflow.mp4", in: 0.3, out: 16.8, speed: 1.83 },
  { id: "f31-closing",  src: "mg-closing.mp4", in: 0.0, out: 17.0, speed: 1.70 },
];

/** The table this run is cutting from. */
const CUT = FAST ? EDIT_FAST : EDIT;

/* --------------------------------------------------------------- stage 1 */

function buildShot(shot) {
  const out = join(SHOTS, `${shot.id}.mp4`);
  // Screen recordings go through recordings/normalized/: Playwright writes
  // webm without reliable timestamps, and -ss/-to against those silently
  // cut the wrong range (or the whole file).
  const src = shot.src.startsWith("mg-")
    ? join(REC, shot.src)
    : join(REC, "normalized", shot.src.replace(/\.webm$/, ".mp4"));
  if (!existsSync(src)) throw new Error(`missing source: ${src}`);

  const args = [];
  const trim = [];
  if (shot.in !== undefined) trim.push("-ss", String(shot.in));
  if (shot.out !== undefined) trim.push("-to", String(shot.out));
  args.push(...trim, "-i", src);

  if (shot.phone) args.push("-loop", "1", "-i", join(ROOT, "motion-graphics", "phone-backdrop.png"));
  const caps = shot.caps ?? [];
  for (const [id] of caps) args.push("-loop", "1", "-i", join(CAP, `${id}.png`));

  const chain = [];
  let v = "0:v";

  if (shot.phone) {
    // A 390px capture, framed: the phone sits centre-screen on the film's
    // own dark field rather than being stretched to fill 16:9.
    chain.push(
      `[${v}]scale=-2:980,setsar=1[ph]`,
      `[1:v]scale=1920:1080,setsar=1[bg]`,
      `[bg][ph]overlay=(W-w)/2:(H-h)/2:shortest=1[v0]`,
    );
    v = "v0";
  } else {
    chain.push(`[${v}]scale=1920:1080,setsar=1[v0]`);
    v = "v0";
  }

  if (shot.speed && shot.speed !== 1) {
    chain.push(`[${v}]setpts=${(1 / shot.speed).toFixed(6)}*PTS[v1]`);
    v = "v1";
  }

  if (shot.push) {
    // Slow push-in, as a shrinking centre crop over an upscaled frame.
    // (`zoompan` is the usual tool and was tried first; it rebuilds its own
    // timeline, which discards the slow-motion applied above, and it costs
    // minutes per shot at this resolution.)
    const k = (shot.push - 1).toFixed(4);
    const d = ((shot.out - shot.in) / (shot.speed ?? 1)).toFixed(3);
    chain.push(
      `[${v}]scale=2304:1296,` +
      `crop=w='2*floor(iw/(1+${k}*min(t/${d}\,1))/2)':` +
      `h='2*floor(ih/(1+${k}*min(t/${d}\,1))/2)':` +
      `x='(iw-ow)/2':y='(ih-oh)/2',` +
      `scale=1920:1080[v2]`,
    );
    v = "v2";
  }

  chain.push(`[${v}]fps=${FPS},format=yuv420p[base]`);
  v = "base";

  const capBase = shot.phone ? 2 : 1;
  caps.forEach(([, at, dur], i) => {
    const fade = 0.38;
    chain.push(
      `[${i + capBase}:v]format=rgba,` +
      `fade=t=in:st=${at.toFixed(2)}:d=${fade}:alpha=1,` +
      `fade=t=out:st=${(at + dur - fade).toFixed(2)}:d=${fade}:alpha=1[c${i}]`,
      // `shortest=1`: the caption is a looped still and therefore an
      // infinite input — without this the overlay never reaches EOF.
      `[${v}][c${i}]overlay=0:0:shortest=1:` +
      `enable='between(t,${at.toFixed(2)},${(at + dur).toFixed(2)})'[o${i}]`,
    );
    v = `o${i}`;
  });

  chain.push(`[${v}]format=yuv420p[vout]`);

  args.push(
    "-filter_complex", chain.join(";"),
    "-map", "[vout]", "-an",
    "-c:v", "libx264", "-preset", "veryfast", "-crf", "16",
    "-pix_fmt", "yuv420p", "-r", String(FPS),
    out,
  );
  ff(args, shot.id);
  const d = probe(out);
  console.log(`  ${shot.id.padEnd(14)} ${d.toFixed(2)}s`);
  return d;
}

/* --------------------------------------------------------------- stage 2 */

/** One xfade chain. Returns the timeline start of each shot, for the SFX. */
function buildReel() {
  const files = CUT.map((s) => join(SHOTS, `${s.id}.mp4`));
  const durs = files.map(probe);

  const args = [];
  for (const f of files) args.push("-i", f);

  const chain = [];
  files.forEach((_, i) => chain.push(`[${i}:v]fps=${FPS},format=yuv420p,setsar=1[n${i}]`));

  // Each cross-fade eats XF seconds of running time.
  const starts = [0];
  let cursor = durs[0];
  let last = "n0";
  for (let i = 1; i < files.length; i += 1) {
    const offset = cursor - XF;
    starts.push(offset);
    // A dissolve between two UI shots; a slide where a chapter card lands.
    const kind = CUT[i].src.startsWith("mg-") ? "fade" : "fade";
    chain.push(`[${last}][n${i}]xfade=transition=${kind}:duration=${XF}:offset=${offset.toFixed(4)}[x${i}]`);
    last = `x${i}`;
    cursor = offset + XF + durs[i] - XF;
    cursor = offset + durs[i];
  }

  const out = join(SHOTS, "reel.mp4");
  args.push(
    "-filter_complex", chain.join(";"),
    "-map", `[${last}]`, "-an",
    "-c:v", "libx264", "-preset", "medium", "-crf", "16",
    "-pix_fmt", "yuv420p", "-r", String(FPS),
    out,
  );
  ff(args, "reel");
  const total = probe(out);
  console.log(`  reel  ${total.toFixed(2)}s`);
  writeFileSync(join(SHOTS, "timeline.json"),
    JSON.stringify({ total, starts, durs, ids: CUT.map((s) => s.id) }, null, 2));
  return { total, starts };
}

/* --------------------------------------------------------------- stage 3 */

/**
 * The score, plus interface sounds placed on the actions they belong to.
 * Positions are read from the reel's own timeline so they stay in sync if
 * a shot length changes.
 */
function buildAudio(total, starts) {
  const at = (id, offset) => {
    const i = CUT.findIndex((s) => s.id === id);
    return i < 0 ? null : starts[i] + offset;
  };

  execFileSync(PY, [join(HERE, "score.py"), total.toFixed(2), AUDIO], { stdio: "inherit" });

  // [sfx file, timeline seconds, gain]
  const cues = (FAST ? [
    ["sfx-click.wav",   at("f06-login", 0.8),    0.5],
    ["sfx-click.wav",   at("f06-login", 2.4),    0.6],
    ["sfx-click.wav",   at("f08-mode", 0.7),     0.5],
    ["sfx-upload.wav",  at("f09-drop", 1.1),     0.75],
    ["sfx-click.wav",   at("f12-extract", 0.1),  0.55],
    ["sfx-done.wav",    at("f15-result", 0.1),   0.6],
    ["sfx-click.wav",   at("f16-evidence", 0.15), 0.45],
    ["sfx-click.wav",   at("f19-hindi", 0.2),    0.45],
    ["sfx-click.wav",   at("f21-amend", 0.4),    0.45],
    ["sfx-upload.wav",  at("f22-saved", 0.2),    0.5],
    ["sfx-approve.wav", at("f24-approve", 1.5),  0.9],
    ["sfx-whoosh.wav",  at("f30-workflow", 0),   0.5],
  ] : [
    ["sfx-click.wav",   at("s05-login", 1.2),   0.5],
    ["sfx-click.wav",   at("s05-login", 2.9),   0.5],
    ["sfx-click.wav",   at("s05-login", 5.2),   0.6],
    ["sfx-click.wav",   at("s07-mode", 1.0),    0.5],
    ["sfx-upload.wav",  at("s08-drop", 1.4),    0.75],
    ["sfx-click.wav",   at("s11-extract", 0.1), 0.55],
    ["sfx-done.wav",    at("s14-result", 0.15), 0.6],
    ["sfx-click.wav",   at("s15-evidence", 0.2), 0.45],
    ["sfx-click.wav",   at("s18-hindi", 0.3),   0.45],
    ["sfx-click.wav",   at("s20-amend", 0.6),   0.45],
    ["sfx-upload.wav",  at("s21-saved", 0.3),   0.5],
    ["sfx-approve.wav", at("s23-approve", 1.9), 0.9],
    ["sfx-whoosh.wav",  at("s29-workflow", 0),  0.5],
  ]).filter(([, t]) => t !== null && t >= 0 && t < total - 0.5);

  const args = ["-i", join(AUDIO, "score.wav")];
  for (const [f] of cues) args.push("-i", join(AUDIO, f));

  const chain = [`[0:a]volume=1.0,aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo[score]`];
  const mixIn = ["[score]"];
  cues.forEach(([, t, g], i) => {
    chain.push(
      `[${i + 1}:a]adelay=${Math.round(t * 1000)}|${Math.round(t * 1000)},` +
      `volume=${g},aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo[s${i}]`,
    );
    mixIn.push(`[s${i}]`);
  });
  chain.push(
    `${mixIn.join("")}amix=inputs=${mixIn.length}:duration=first:normalize=0,` +
    `alimiter=limit=0.95:level=disabled,` +
    `atrim=0:${total.toFixed(3)},asetpts=N/SR/TB[aout]`,
  );

  const out = join(AUDIO, "mix.wav");
  args.push("-filter_complex", chain.join(";"), "-map", "[aout]",
    "-c:a", "pcm_s16le", "-ar", "48000", "-ac", "2", out);
  ff(args, "audio mix");
  console.log(`  mix  ${probe(out).toFixed(2)}s  (${cues.length} ui cues)`);
}

/* --------------------------------------------------------------- stage 4 */

function buildFinal() {
  const out = join(ROOT, FAST ? "final-product-demo-90s.mp4" : "final-product-demo.mp4");
  ff([
    "-i", join(SHOTS, "reel.mp4"),
    "-i", join(AUDIO, "mix.wav"),
    "-map", "0:v", "-map", "1:a",
    "-c:v", "libx264", "-preset", "slow", "-crf", "18",
    "-profile:v", "high", "-level", "4.1", "-pix_fmt", "yuv420p",
    "-x264-params", "keyint=60:min-keyint=30",
    // -15 LUFS with 1.5 dB of true-peak headroom: the web delivery target,
    // and quiet enough to talk over in a meeting.
    "-af", "loudnorm=I=-15:TP=-1.5:LRA=9",
    "-c:a", "aac", "-b:a", "256k", "-ar", "48000", "-ac", "2",
    "-movflags", "+faststart", "-shortest",
    out,
  ], "final");
  console.log(`\n✓ ${out}  ${probe(out).toFixed(2)}s`);
}

/* ------------------------------------------------------------------ main */

const stage = process.argv.slice(2).find((a) => !a.startsWith("--")) ?? "all";

if (stage === "shots" || stage === "all") {
  console.log("\n── shots");
  // `shots s14-result s28-mobile` rebuilds just those, for iterating.
  const only = process.argv.slice(3).filter((a) => !a.startsWith("--"));
  for (const s of CUT) {
    if (only.length && !only.includes(s.id)) continue;
    buildShot(s);
  }
}
let timeline = null;
if (stage === "reel" || stage === "all") {
  console.log("\n── reel");
  timeline = buildReel();
}
if (stage === "audio" || stage === "all") {
  console.log("\n── audio");
  if (!timeline) {
    const t = JSON.parse(execFileSync("cat", [join(SHOTS, "timeline.json")]).toString());
    timeline = { total: t.total, starts: t.starts };
  }
  buildAudio(timeline.total, timeline.starts);
}
if (stage === "final" || stage === "all") {
  console.log("\n── final");
  buildFinal();
}
