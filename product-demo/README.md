# product-demo

The Evalu product film, and everything used to make it.

```
final-product-demo-90s.mp4 1920×1080 · 30 fps · H.264/AAC · 1:30.57 · 48 MB  ← the fast cut
final-product-demo.mp4     1920×1080 · 30 fps · H.264/AAC · 2:47.70 · 83 MB  ← the long cut
storyboard.md              scene map, 30-shot list with timings, visual and audio direction
feature-inventory.md       what the product does, what the film shows, what has no UI
screen-inventory.md        all 25 screens, the evidence for each, and the capture environment

assets/screens/            24 full-resolution stills, straight from the running app
assets/bilingual-answer-sheet.png   the real sheet used for the live runs
assets/local_dev.db.before-demo     database snapshot taken before any demo run
recordings/                raw Playwright captures (.webm) + mg-*.mp4 motion-graphics renders
recordings/normalized/     the captures re-timed to constant frame rate
motion-graphics/           scenes.html, the brand fonts, both caption sets, the phone backdrop
audio/                     score.wav, the five UI effects, and the final mix
frames/shots/              the long cut's 30 shots and timeline.json
frames/shots-fast/         the fast cut's 31 shots and timeline.json
source/                    the production pipeline
```

## The pipeline

| Script | Does |
|---|---|
| `source/capture.mjs` | Drives the real app with Playwright. Segments: `landing login upload live workflow history mobile` |
| `source/render-motion.mjs` | Renders `motion-graphics/scenes.html` to frame-exact PNG sequences, then to `mg-*.mp4` |
| `source/captions.mjs` | Lower-third callouts for the long cut — heading plus a sentence |
| `source/captions-fast.mjs` | One-line callouts for the 1:30 cut |
| `source/score.py` | Synthesises the original instrumental and the UI sound effects |
| `source/assemble.mjs` | `shots` → `reel` → `audio` → `final`; add `--fast` for the 1:30 cut |

## Rebuilding

The motion graphics, captions, score and edit rebuild from what is here:

```bash
cd product-demo/source
node render-motion.mjs      # ~15 min — repopulates frames/<scene>/ and mg-*.mp4
node captions.mjs && node assemble.mjs all           # the 2:47 cut
node captions-fast.mjs && node assemble.mjs all --fast   # the 1:30 cut
```

Re-capturing the application needs the stack running (`make api`,
`make frontend`) and a signed-in session:

```bash
node capture.mjs login          # writes source/session.json
node capture.mjs landing upload history mobile
```

`capture.mjs workflow` and `capture.mjs live` each perform a **real AI
evaluation** and spend DeepSeek credit. Every other segment is free.

## Two things worth knowing

**Nothing in the film is a mockup.** Every frame of UI is the real
application rendering real rows from `backend/local_dev.db`. The only
manipulations are playback speed (noted per shot in `storyboard.md`), a
subtle push-in on five otherwise-static shots, and hiding the Next.js
dev-server badge.

**The product is smaller than the README suggests.** The current frontend
has four routes; 58 of the backend's 67 endpoints have no UI. See §1 of
`feature-inventory.md`.
