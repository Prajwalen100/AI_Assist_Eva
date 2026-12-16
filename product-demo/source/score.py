"""Original instrumental score and UI sound effects for the product film.

Everything here is synthesised from scratch — oscillators, envelopes and
filtered noise — so the result is an original work with no licence attached
to it. No sample library, no commercial track, nothing to clear.

The cue follows the film: a sparse cinematic open, a build into the feature
walkthrough, a sustained main section, a lift for the workflow summary, and
a stripped-back close.

    python3 score.py <duration_seconds> <outdir>
"""
from __future__ import annotations

import sys
import wave
from pathlib import Path

import numpy as np

SR = 48_000
BPM = 96.0
BEAT = 60.0 / BPM          # 0.625 s
BAR = 4 * BEAT             # 2.5 s

# ----------------------------------------------------------------- pitch

def hz(note: str) -> float:
    """Scientific pitch ("A2", "C#4") to frequency."""
    names = {"C": 0, "C#": 1, "D": 2, "D#": 3, "E": 4, "F": 5, "F#": 6,
             "G": 7, "G#": 8, "A": 9, "A#": 10, "B": 11}
    name, octave = note[:-1], int(note[-1])
    return 440.0 * 2 ** ((names[name] + (octave - 4) * 12 - 9) / 12.0)


# A minor: i – VI – III – VII. Hopeful without being saccharine, and it
# loops for three minutes without announcing the seam.
PROGRESSION = [
    ("A2", ["A3", "C4", "E4"], ["A4", "C5", "E5", "C5"]),
    ("F2", ["F3", "A3", "C4"], ["F4", "A4", "C5", "A4"]),
    ("C3", ["C4", "E4", "G4"], ["C5", "E5", "G5", "E5"]),
    ("G2", ["G3", "B3", "D4"], ["G4", "B4", "D5", "B4"]),
]


# ------------------------------------------------------------- utilities

def env(n: int, attack: float, decay: float, sustain: float, release: float) -> np.ndarray:
    """A standard ADSR over `n` samples; times in seconds."""
    a, d, r = int(attack * SR), int(decay * SR), int(release * SR)
    a, d, r = max(a, 1), max(d, 1), max(r, 1)
    s = max(n - a - d - r, 0)
    return np.concatenate([
        np.linspace(0, 1, a),
        np.linspace(1, sustain, d),
        np.full(s, sustain),
        np.linspace(sustain, 0, r),
    ])[:n]


def onepole(x: np.ndarray, cutoff: float) -> np.ndarray:
    """One-pole lowpass, applied in the frequency domain.

    A sample-by-sample IIR in Python costs minutes over a three-minute
    score; the same single-pole magnitude response via one FFT costs
    milliseconds and is indistinguishable here.
    """
    n = x.size
    if n == 0:
        return x
    spec = np.fft.rfft(x)
    freqs = np.fft.rfftfreq(n, 1.0 / SR)
    spec *= 1.0 / np.sqrt(1.0 + (freqs / max(cutoff, 1.0)) ** 2)
    return np.fft.irfft(spec, n)


def softclip(x: np.ndarray) -> np.ndarray:
    """Tanh saturation — glues the mix and stops stacked pads from spiking."""
    return np.tanh(x * 1.25) / np.tanh(1.25)


def place(buf: np.ndarray, sig: np.ndarray, at: float, gain: float = 1.0) -> None:
    """Add `sig` into `buf` at `at` seconds, clipped to the buffer."""
    i = int(at * SR)
    if i >= buf.size or i < 0:
        return
    n = min(sig.size, buf.size - i)
    buf[i:i + n] += sig[:n] * gain


# --------------------------------------------------------------- voices

def pad(freq: float, dur: float, detune: float = 0.004) -> np.ndarray:
    """Wide, slow-attack pad: three detuned saws, filtered and tremoloed."""
    n = int(dur * SR)
    t = np.arange(n) / SR
    out = np.zeros(n)
    for k, cents in enumerate((-detune, 0.0, detune)):
        f = freq * (1 + cents)
        # Band-limited-ish saw by summing harmonics.
        for h in range(1, 11):
            out += np.sin(2 * np.pi * f * h * t + k) / (h * 1.5)
    out = onepole(out, 1400)
    out *= env(n, 0.55, 0.4, 0.72, max(dur * 0.35, 0.3))
    out *= 1 + 0.055 * np.sin(2 * np.pi * 4.3 * t)     # slow tremolo
    return out * 0.055


def sub(freq: float, dur: float) -> np.ndarray:
    """Sine bass with a touch of second harmonic, so it reads on laptops."""
    n = int(dur * SR)
    t = np.arange(n) / SR
    sig = np.sin(2 * np.pi * freq * t) + 0.22 * np.sin(2 * np.pi * freq * 2 * t)
    return sig * env(n, 0.012, 0.22, 0.6, dur * 0.45) * 0.3


def pluck(freq: float, dur: float, bright: float = 1.0) -> np.ndarray:
    """Short triangle-ish pluck for the arpeggio."""
    n = int(dur * SR)
    t = np.arange(n) / SR
    sig = (np.sin(2 * np.pi * freq * t)
           + 0.33 * bright * np.sin(2 * np.pi * freq * 2 * t)
           + 0.14 * bright * np.sin(2 * np.pi * freq * 3 * t))
    return sig * env(n, 0.004, 0.10, 0.22, dur * 0.8) * 0.085


def bell(freq: float, dur: float) -> np.ndarray:
    """Inharmonic bell for the open and close."""
    n = int(dur * SR)
    t = np.arange(n) / SR
    sig = np.zeros(n)
    for mult, amp, dec in ((1.0, 1.0, 1.4), (2.76, 0.42, 0.9),
                           (5.40, 0.18, 0.55), (8.93, 0.08, 0.35)):
        sig += amp * np.sin(2 * np.pi * freq * mult * t) * np.exp(-t / (dec * dur))
    return sig * 0.07


def kick(dur: float = 0.42) -> np.ndarray:
    """Pitch-swept sine. Soft — this is a product film, not a trailer."""
    n = int(dur * SR)
    t = np.arange(n) / SR
    f = 118 * np.exp(-t * 26) + 44
    sig = np.sin(2 * np.pi * np.cumsum(f) / SR)
    return sig * np.exp(-t * 11) * 0.42


def hat(dur: float = 0.055, seed: int = 0) -> np.ndarray:
    n = int(dur * SR)
    rng = np.random.default_rng(seed)
    sig = rng.normal(0, 1, n)
    sig = sig - onepole(sig, 6500)          # crude highpass
    return sig * np.exp(-np.arange(n) / SR * 90) * 0.07


def clap(dur: float = 0.26, seed: int = 1) -> np.ndarray:
    n = int(dur * SR)
    rng = np.random.default_rng(seed)
    sig = rng.normal(0, 1, n)
    sig = onepole(sig, 3200) - onepole(sig, 700)
    return sig * np.exp(-np.arange(n) / SR * 18) * 0.17


def riser(dur: float, seed: int = 7) -> np.ndarray:
    """Noise sweep into a transition."""
    n = int(dur * SR)
    t = np.arange(n) / SR
    rng = np.random.default_rng(seed)
    noise = rng.normal(0, 1, n)
    # Opening filter, as a crossfade from a dull band to a bright one —
    # cheaper than a time-varying filter and the same effect by ear.
    dull = onepole(noise, 700)
    bright = noise - onepole(noise, 2600)
    openness = (t / dur) ** 1.5
    noise = dull * (1 - openness) + bright * openness
    tone = np.sin(2 * np.pi * np.cumsum(220 + 900 * (t / dur) ** 2) / SR)
    sig = (noise * 0.6 + tone * 0.25) * (t / dur) ** 2.2
    sig *= np.hanning(n) ** 0.4
    return sig * 0.16


def impact(dur: float = 1.8) -> np.ndarray:
    """Low boom to land a title."""
    n = int(dur * SR)
    t = np.arange(n) / SR
    sig = (np.sin(2 * np.pi * 52 * t) + 0.5 * np.sin(2 * np.pi * 34 * t))
    rng = np.random.default_rng(3)
    sig += onepole(rng.normal(0, 1, n), 180) * 0.8
    return sig * np.exp(-t * 2.6) * 0.3


# ------------------------------------------------------- reverb (cheap)

def reverb(x: np.ndarray, mix: float = 0.26) -> np.ndarray:
    """A few delay taps with feedback. Enough space to sound produced."""
    out = x.copy()
    for delay_ms, gain in ((37, 0.42), (61, 0.33), (89, 0.27),
                           (127, 0.21), (173, 0.15), (227, 0.10)):
        d = int(delay_ms * SR / 1000)
        tail = np.zeros_like(x)
        tail[d:] = x[:-d] * gain
        out += tail * mix
    return out


# ------------------------------------------------------------ the piece

def build_score(total: float) -> np.ndarray:
    """Arrange the cue to `total` seconds, shaped to the film's sections."""
    n = int(total * SR)
    pads = np.zeros(n)
    bass = np.zeros(n)
    arps = np.zeros(n)
    bells = np.zeros(n)
    drums = np.zeros(n)
    fx = np.zeros(n)

    bars = int(np.ceil(total / BAR)) + 1

    # Section boundaries, in seconds, matched to the edit.
    OPEN_END = 26.0        # sparse
    BUILD_END = 46.0       # percussion enters
    LIFT = total - 46.0    # workflow summary lifts
    OUTRO = total - 20.0   # strip back for the close

    for b in range(bars):
        t0 = b * BAR
        if t0 >= total:
            break
        root, chord, arp = PROGRESSION[b % 4]

        # --- pad: present throughout, thinner at the edges
        pad_gain = 1.0
        if t0 < OPEN_END:
            pad_gain = 0.72
        if t0 > OUTRO:
            pad_gain = 0.85
        for note in chord:
            place(pads, pad(hz(note), BAR * 1.15), t0, pad_gain)
        # An octave-up voice from the build onwards opens the top end.
        if OPEN_END <= t0 < OUTRO:
            place(pads, pad(hz(chord[-1]) * 2, BAR * 1.1, 0.006), t0, 0.5)

        # --- sub bass
        if t0 > 8.0:
            place(bass, sub(hz(root), BAR * 0.92), t0, 1.0 if t0 > BUILD_END else 0.7)
            if t0 > BUILD_END:
                place(bass, sub(hz(root), BEAT * 1.4), t0 + BEAT * 2.5, 0.55)

        # --- bell motif: opens the film and closes it
        if t0 < OPEN_END or t0 > OUTRO:
            place(bells, bell(hz(arp[0]), BAR * 0.8), t0, 0.9)
            place(bells, bell(hz(arp[2]), BAR * 0.55), t0 + BEAT * 2, 0.55)

        # --- arpeggio: the engine of the walkthrough
        if t0 > OPEN_END - 4:
            density = 4 if t0 < BUILD_END else 8
            ramp = min(1.0, (t0 - (OPEN_END - 4)) / 10.0)
            for i in range(density):
                note = arp[i % len(arp)]
                oct_up = 2.0 if (t0 > LIFT and i % 2 == 1) else 1.0
                place(arps, pluck(hz(note) * oct_up, BEAT * 0.9, 1.0),
                      t0 + i * (BAR / density), ramp * (0.85 if density == 8 else 1.0))

        # --- percussion
        if t0 > BUILD_END - BAR:
            ramp = min(1.0, (t0 - (BUILD_END - BAR)) / 6.0)
            if t0 > OUTRO:                       # drop the kit for the close
                ramp *= max(0.0, 1 - (t0 - OUTRO) / 8.0)
            place(drums, kick(), t0, ramp)
            place(drums, kick(), t0 + BEAT * 2, ramp * 0.9)
            place(drums, clap(seed=b), t0 + BEAT, ramp * 0.85)
            place(drums, clap(seed=b + 50), t0 + BEAT * 3, ramp * 0.85)
            for i in range(8):
                place(drums, hat(seed=b * 8 + i), t0 + i * BEAT / 2,
                      ramp * (0.95 if i % 2 == 0 else 0.55))

    # --- transitions: a riser into each major section, an impact on landing
    for at in (OPEN_END - 2.2, BUILD_END - 2.2, LIFT - 2.2):
        if 0 < at < total:
            place(fx, riser(2.2, seed=int(at)), at, 1.0)
    for at in (0.2, OPEN_END, BUILD_END, LIFT):
        if 0 <= at < total:
            place(fx, impact(), at, 0.85 if at > 1 else 1.0)

    # --- mix
    mix = (reverb(pads, 0.30) * 1.00
           + bass * 1.00
           + reverb(arps, 0.34) * 0.90
           + reverb(bells, 0.40) * 0.85
           + drums * 0.80
           + reverb(fx, 0.25) * 0.75)

    # Gentle stereo: delay one side a few samples and tilt the voices.
    wide = int(0.012 * SR)
    left = mix.copy()
    right = np.concatenate([np.zeros(wide), mix[:-wide]])
    stereo = np.stack([left * 0.98 + right * 0.1,
                       right * 0.98 + left * 0.1], axis=1)

    stereo = softclip(stereo * 0.85)

    # Top and tail so the cue never clicks in or out.
    fade_in, fade_out = int(2.5 * SR), int(5.0 * SR)
    stereo[:fade_in] *= np.linspace(0, 1, fade_in)[:, None] ** 1.6
    stereo[-fade_out:] *= np.linspace(1, 0, fade_out)[:, None] ** 1.3

    peak = np.abs(stereo).max()
    return stereo / peak * 0.89 if peak > 0 else stereo


# ----------------------------------------------------------- UI effects

def ui_effects() -> dict[str, np.ndarray]:
    """Small, quiet interface sounds laid under specific on-screen actions."""
    out: dict[str, np.ndarray] = {}

    # A soft tick for a click.
    n = int(0.09 * SR)
    t = np.arange(n) / SR
    click = (np.sin(2 * np.pi * 1850 * t) * np.exp(-t * 85)
             + np.sin(2 * np.pi * 2750 * t) * np.exp(-t * 130) * 0.4)
    out["click"] = click * 0.28

    # Upload: a short rising two-tone.
    n = int(0.28 * SR)
    t = np.arange(n) / SR
    up = (np.sin(2 * np.pi * hz("E5") * t) * np.exp(-t * 11)
          + np.sin(2 * np.pi * hz("B5") * t) * np.exp(-t * 9) * 0.55)
    out["upload"] = up * 0.22

    # Done: a three-note figure, the same shape as the app's own cue.
    n = int(1.5 * SR)
    done = np.zeros(n)
    for i, note in enumerate(("C5", "E5", "G5")):
        place(done, bell(hz(note), 1.0), i * 0.11, 1.0)
    out["done"] = done * 1.5

    # Approve: lower, settled, final.
    n = int(2.2 * SR)
    appr = np.zeros(n)
    for i, note in enumerate(("G4", "C5", "E5", "G5")):
        place(appr, bell(hz(note), 1.5), i * 0.095, 1.0)
    place(appr, impact(1.2), 0.0, 0.35)
    out["approve"] = appr * 1.4

    # Whoosh for a scene transition.
    dur = 0.6
    n = int(dur * SR)
    t = np.arange(n) / SR
    rng = np.random.default_rng(11)
    noise = rng.normal(0, 1, n)
    # Same dull→bright crossfade trick as the riser, then back down.
    open_amt = np.sin(np.pi * t / dur)[:, None].ravel()
    sweep = (onepole(noise, 600) * (1 - open_amt)
             + (noise - onepole(noise, 2200)) * open_amt)
    out["whoosh"] = sweep * np.hanning(n) * 0.14

    return out


def write_wav(path: Path, data: np.ndarray) -> None:
    """16-bit PCM. Mono input is duplicated to stereo."""
    if data.ndim == 1:
        data = np.stack([data, data], axis=1)
    peak = np.abs(data).max()
    if peak > 1.0:
        data = data / peak * 0.98
    pcm = (np.clip(data, -1, 1) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())
    print(f"  {path.name}  {data.shape[0] / SR:.2f}s")


def main() -> None:
    total = float(sys.argv[1]) if len(sys.argv) > 1 else 190.0
    outdir = Path(sys.argv[2] if len(sys.argv) > 2 else ".")
    outdir.mkdir(parents=True, exist_ok=True)

    print(f"score  {total:.1f}s @ {BPM:.0f} BPM")
    write_wav(outdir / "score.wav", build_score(total))

    print("ui effects")
    for name, sig in ui_effects().items():
        write_wav(outdir / f"sfx-{name}.wav", sig)


if __name__ == "__main__":
    main()
