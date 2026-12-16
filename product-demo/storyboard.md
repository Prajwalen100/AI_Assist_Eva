# Storyboard — Evalu product film

**Two cuts, same material, same feature list.**

| File | Length | Size | For |
|---|---|---|---|
| `final-product-demo-90s.mp4` | **1:30.57** | 48 MB | The default. Fast, one line per screen. |
| `final-product-demo.mp4` | 2:47.70 | 83 MB | The long cut. A full sentence of explanation per feature. |

Both: 1920×1080 · 30 fps · H.264 High / yuv420p · AAC 48 kHz stereo · no
watermark. Sections below describe the long cut; the 1:30 is at the end.

Every frame of application UI in this film is the real Next.js app running
against the real FastAPI backend and the real development database. Nothing
is a mockup, and no screen was redrawn for the camera.

---

## Scene map

| Scene | In | Out | Content |
|---|---|---|---|
| 1 — Cinematic introduction | 0:00.00 | 0:11.00 | Logo, wordmark, tagline |
| 2 — The problem & the principle | 0:10.55 | 0:28.55 | Kinetic typography, three costs, the turn |
| 3 — Product overview | 0:28.10 | 0:43.73 | The real homepage, scrolled |
| 4 — Feature demonstration | 0:43.28 | 2:14.56 | Nine chapters, real UI throughout |
| 5 — Complete workflow | 2:14.11 | 2:31.11 | The five steps, end to end |
| 6 — Closing & call to action | 2:30.66 | 2:47.66 | Logo, benefits, CTA |

All cuts are 0.45 s cross-dissolves.

---

## Shot list

| # | Shot | In | Out | Source | Treatment | On-screen caption |
|---|---|---|---|---|---|---|
| 1 | `s01-intro` | 0:00.00 | 0:11.00 | motion graphics | logo draw-on, light sweep, 1.065× push | — |
| 2 | `s02-problem` | 0:10.55 | 0:28.55 | motion graphics | staggered card reveal, riser into the turn | — |
| 3 | `s03-landing` | 0:28.10 | 0:43.73 | `01-landing` 0.95–14.2 s @ 0.85× | real page scroll | The pitch, in one line · Why it exists · The difference · Four steps, no setup |
| 4 | `s04-t1` | 0:43.28 | 0:46.28 | chapter card 01 | “One account. One way in.” | — |
| 5 | `s05-login` | 0:45.83 | 0:52.57 | `02-login` 1.0–7.2 s @ 0.92× | real sign-in, cursor + click rings | Teacher sign-in |
| 6 | `s06-t2` | 0:52.12 | 0:55.12 | chapter card 02 | “One file, or two.” | — |
| 7 | `s07-mode` | 0:54.67 | 0:59.27 | `03-upload` 1.0–5.6 s | one-file ↔ two-file toggle | One file, or two |
| 8 | `s08-drop` | 0:58.82 | 1:02.55 | `03-upload` 5.6–8.5 s @ 0.78× | file chosen, zone turns green | Drag, drop, done |
| 9 | `s09-title` | 1:02.10 | 1:06.54 | `03-upload` 8.5–12.9 s | optional title typed | Name it, optionally |
| 10 | `s10-t3` | 1:06.09 | 1:09.09 | chapter card 03 | “Watch it read.” | — |
| 11 | `s11-extract` | 1:08.64 | 1:14.44 | `05-workflow` 5.4–11.2 s | **live** transcription phase | Reading the pages |
| 12 | `s12-grade` | 1:13.99 | 1:19.02 | `05-workflow` 11.2–51.5 s @ **8×** | marking phase, fast-forwarded | Marking each answer |
| 13 | `s13-t4` | 1:18.57 | 1:21.57 | chapter card 04 | “It shows its working.” | — |
| 14 | `s14-result` | 1:21.12 | 1:25.39 | `05-workflow` 53.3–56.7 s @ 0.8×, 1.05× push | the result lands | The result |
| 15 | `s15-evidence` | 1:24.94 | 1:28.97 | `05-workflow` 56.7–59.0 s @ 0.58× | “show the working” expands | It shows its working |
| 16 | `s16-quote` | 1:28.52 | 1:31.85 | `05-workflow` 58.2–59.2 s @ 0.3×, 1.08× push | the quoted spans | Quoted, not asserted |
| 17 | `s17-t5` | 1:31.40 | 1:34.40 | chapter card 05 | “हिन्दी and English, equally.” | — |
| 18 | `s18-hindi` | 1:33.95 | 1:37.95 | `05-workflow` 59.2–62.4 s @ 0.8× | feedback switches language | हिन्दी and English |
| 19 | `s19-t6` | 1:37.50 | 1:40.50 | chapter card 06 | “It cannot overrule you.” | — |
| 20 | `s20-amend` | 1:40.05 | 1:44.65 | `05-workflow` 62.4–66.3 s @ 0.85× | teacher edits 10 → 8 | Click any mark to change it |
| 21 | `s21-saved` | 1:44.20 | 1:47.87 | `05-workflow` 66.1–68.1 s @ 0.55×, 1.05× push | “Your mark”, total recalculated | Your mark, on the record |
| 22 | `s22-t7` | 1:47.42 | 1:50.42 | chapter card 07 | “Nothing is final until you approve.” | — |
| 23 | `s23-approve` | 1:49.97 | 1:54.54 | `05-workflow` 70.5–73.2 s @ 0.6× | the gate, then Approved | Nothing is final until you approve · Approved |
| 24 | `s24-t8` | 1:54.09 | 1:57.09 | chapter card 08 | “Every run, kept.” | — |
| 25 | `s25-hist` | 1:56.64 | 2:00.77 | `06-history` 1.0–5.1 s | nine real past runs | Everything marked before |
| 26 | `s26-past` | 2:00.32 | 2:04.09 | `06-history` 6.0–9.2 s @ 0.85×, 1.05× push | a run reopened | Reopen any run |
| 27 | `s27-t9` | 2:03.64 | 2:06.64 | chapter card 09 | “And on a phone.” | — |
| 28 | `s28-mobile` | 2:06.19 | 2:14.56 | `06-mobile` 0.8–9.2 s | 390×844 capture, framed centre-screen | The same product at 390px |
| 29 | `s29-workflow` | 2:14.11 | 2:31.11 | motion graphics | five-step flow, dots flaring in sequence | — |
| 30 | `s30-closing` | 2:30.66 | 2:47.66 | motion graphics | logo, four benefits, CTA, fade to black | — |

**Speed changes are the only manipulation of the footage.** Shot 12 is
fast-forwarded 8× because the marking phase of a real run takes 40 seconds of
wall-clock time for two questions; everything else is between 0.3× and 1×,
i.e. slowed or real time, never sped up to overstate performance.

---

## Visual direction

| | |
|---|---|
| Palette | The app's own tokens: `--ink-900 #1b2b4d`, `--ink-950 #111c33`, `--brand-500 #4c6cf5`, `--brand-300 #9db0ff`, deep field `#0a1226` |
| Type | Poppins 500/600/700 (display) and Inter (body) — the exact `.woff2` files the app ships, copied from its build output into `motion-graphics/fonts/` |
| Logo | The `Logo.tsx` SVG, inlined verbatim, with the tick animated as a stroke-dash reveal |
| Background | Two drifting aurora blobs — the dark-mode cousin of the app's own `.aurora` field — over deep navy |
| Particles | 150 depth-sorted motes, deterministic, rising and swaying |
| Light | One raking sweep per reveal, timed to the musical impact |
| Grain | Deterministic 180×180 tile at 5.5 % opacity |
| Vignette | Radial, 42 % → 100 %, keeps the eye centre-frame |
| Cursor | A brand-blue ring that glides, scales down on press, and emits a ping ring |
| Captions | Bottom-left lower third, navy glass, 4 px brand rule, 0.38 s alpha fades |
| Easing | `outQuint` / `outCubic` for entrances, `inOutCubic` for pushes, `outBack` for the logo spark |

The application UI is never restyled, recoloured, or re-laid-out. Motion
graphics sit around and between it.

---

## Audio

Original instrumental, synthesised from oscillators and filtered noise in
`source/score.py`. No sample library, no third-party track, nothing to
license.

| | |
|---|---|
| Key / tempo | A minor, 96 BPM, i–VI–III–VII (Am–F–C–G) |
| 0:00–0:26 | Sparse open — pad, bell motif, first impact |
| 0:26–0:46 | Build — arpeggio enters and thickens, sub bass firms |
| 0:46–2:01 | Main — kit enters, eighth-note arp, full pad stack |
| 2:01–2:27 | Lift for the workflow summary — octave-up arp |
| 2:27–2:47 | Strip back — kit drops, bells return, five-second fade |
| Transitions | Noise risers at 0:24, 0:44 and 2:01; low impacts on each landing |
| UI sound | 13 cues placed on real on-screen actions — clicks, the upload tone, the completion bell, the approval chord |
| Delivery | −13.7 LUFS integrated, −2.3 dBFS true peak, AAC 256 kbps |

---

## How it was produced

```
capture.mjs      Playwright drives the real app; webm + stills
                 → recordings/, assets/screens/
(normalise)      webm → CFR MP4, because Playwright's webm carries
                 unusable timestamps
scenes.html      deterministic seek(t) compositions
render-motion.mjs frame-exact PNG sequences → mg-*.mp4
captions.mjs     lower thirds as transparent PNGs
score.py         original score + UI effects → audio/
assemble.mjs     shots → reel → audio mix → final-product-demo.mp4
```

Re-render the whole film from the existing captures:

```bash
cd product-demo/source && node render-motion.mjs && node captions.mjs && node assemble.mjs all
```


---

# The 1:30 cut

`final-product-demo-90s.mp4` — 31 shots, 90.57 s, 0.30 s cross-dissolves.

**Nothing was cut from the feature list.** All nine chapters and all 34
demonstrated features survive. The 77 seconds come from three places:

1. **Motion graphics, which carry no product information.** Intro 11 → 6 s,
   closing 17 → 10 s, workflow 17 → 9 s, and the nine chapter cards 3.0 →
   1.3 s each. That alone is 48 s.
2. **Dwell time on each screen.** Footage that played at 0.3–1× in the long
   cut now runs at roughly 0.8–1.9×; the marking phase goes from 8× to 14×.
3. **The captions.** A heading plus a sentence needs three and a half
   seconds. At this pace a shot is on screen for two, so the fast cut uses
   one short line — same claim, fewer words (`captions-fast.mjs`).

The problem scene is **split rather than uniformly sped up**: the three
costs (0–6.2 s at 1.48×) and the turn (11.8–17.2 s at 1.64×) are trimmed
separately, because flattening the whole 18 s to 7.5 s would have made the
stat cards unreadable.

## Shot list — 1:30 cut

| Shot | In | Out | Length |
|---|---|---|---|
| `f01-intro` | 0:00.00 | 0:06.00 | 6.00 |
| `f02-problem` | 0:05.70 | 0:09.90 | 4.20 |
| `f03-turn` | 0:09.60 | 0:12.90 | 3.30 |
| `f04-landing` | 0:12.60 | 0:21.10 | 8.50 |
| `f05-t1` | 0:20.80 | 0:22.10 | 1.30 |
| `f06-login` | 0:21.80 | 0:25.00 | 3.20 |
| `f07-t2` | 0:24.70 | 0:26.00 | 1.30 |
| `f08-mode` | 0:25.70 | 0:28.50 | 2.80 |
| `f09-drop` | 0:28.20 | 0:30.60 | 2.40 |
| `f10-title` | 0:30.30 | 0:32.70 | 2.40 |
| `f11-t3` | 0:32.40 | 0:33.70 | 1.30 |
| `f12-extract` | 0:33.40 | 0:36.60 | 3.20 |
| `f13-grade` | 0:36.30 | 0:39.10 | 2.80 |
| `f14-t4` | 0:38.80 | 0:40.10 | 1.30 |
| `f15-result` | 0:39.80 | 0:42.63 | 2.83 |
| `f16-evidence` | 0:42.33 | 0:45.20 | 2.87 |
| `f17-quote` | 0:44.90 | 0:47.27 | 2.37 |
| `f18-t5` | 0:46.97 | 0:48.27 | 1.30 |
| `f19-hindi` | 0:47.97 | 0:50.77 | 2.80 |
| `f20-t6` | 0:50.47 | 0:51.77 | 1.30 |
| `f21-amend` | 0:51.47 | 0:54.67 | 3.20 |
| `f22-saved` | 0:54.37 | 0:57.00 | 2.63 |
| `f23-t7` | 0:56.70 | 0:58.00 | 1.30 |
| `f24-approve` | 0:57.70 | 0:61.17 | 3.47 |
| `f25-t8` | 0:60.87 | 0:62.17 | 1.30 |
| `f26-hist` | 0:61.87 | 0:64.70 | 2.83 |
| `f27-past` | 0:64.40 | 0:67.00 | 2.60 |
| `f28-t9` | 0:66.70 | 0:68.00 | 1.30 |
| `f29-mobile` | 0:67.70 | 0:72.14 | 4.43 |
| `f30-workflow` | 0:71.84 | 0:80.84 | 9.00 |
| `f31-closing` | 0:80.54 | 0:90.54 | 10.00 |

## Rebuilding it

```bash
cd product-demo/source
node captions-fast.mjs
node assemble.mjs all --fast
```

`--fast` swaps the edit table, the caption set, the cross-fade length, the
sound-cue positions and the output filename. Without it, the same script
rebuilds the long cut.
