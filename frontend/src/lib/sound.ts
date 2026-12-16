"use client";

/**
 * Small interface sounds, synthesised rather than loaded.
 *
 * Three reasons there are no audio files here: nothing to download, nothing
 * to go missing, and the tones can be tuned in code rather than re-exported.
 * The Web Audio API is a few lines for what these need to be.
 *
 * Rules this module keeps to, because sound in a work tool is easy to get
 * wrong:
 *
 *  - It is OFF until the user turns it on, and the choice is remembered.
 *    Audio that plays unasked in a staff room is a reason to close the tab.
 *  - It respects `prefers-reduced-motion`, which is the closest standard
 *    signal for "do not surprise me".
 *  - Every sound is under 400ms and quiet (peak gain 0.07). These mark the
 *    end of a wait; they are not an achievement chime.
 *  - Failure is silent. A blocked AudioContext must never break a flow that
 *    was really about marking a paper.
 */

const STORAGE_KEY = "evalu.sound";

type Tone = { freq: number; at: number; length: number; gain?: number };

/** Voicings. Thirds and fifths, so two notes together are not a clash. */
const SOUNDS: Record<string, Tone[]> = {
  // A soft double-blip: the file landed.
  upload: [
    { freq: 523.25, at: 0, length: 0.07 },
    { freq: 659.25, at: 0.08, length: 0.1 },
  ],
  // Rising major triad: marking finished, come and look.
  done: [
    { freq: 523.25, at: 0, length: 0.11 },
    { freq: 659.25, at: 0.1, length: 0.11 },
    { freq: 783.99, at: 0.2, length: 0.18 },
  ],
  // A single warm note: approved, and that is that.
  approve: [
    { freq: 659.25, at: 0, length: 0.09 },
    { freq: 987.77, at: 0.09, length: 0.2, gain: 0.05 },
  ],
  // Low and short. Something needs attention; it is not an alarm.
  problem: [
    { freq: 311.13, at: 0, length: 0.14 },
    { freq: 233.08, at: 0.13, length: 0.2 },
  ],
};

export type SoundName = keyof typeof SOUNDS;

export function soundEnabled(): boolean {
  if (typeof window === "undefined") return false;
  try {
    return window.localStorage.getItem(STORAGE_KEY) === "on";
  } catch {
    // Private windows and blocked site data both throw here.
    return false;
  }
}

export function setSoundEnabled(on: boolean) {
  try {
    window.localStorage.setItem(STORAGE_KEY, on ? "on" : "off");
  } catch {
    /* Preference simply will not persist; sound still works this session. */
  }
}

let context: AudioContext | null = null;

function audio(): AudioContext | null {
  if (typeof window === "undefined") return null;
  try {
    const Ctor =
      window.AudioContext ??
      (window as unknown as { webkitAudioContext?: typeof AudioContext })
        .webkitAudioContext;
    if (!Ctor) return null;
    context ??= new Ctor();
    // Browsers suspend contexts created before a gesture; resuming inside a
    // handler is what makes the first sound actually play.
    if (context.state === "suspended") void context.resume();
    return context;
  } catch {
    return null;
  }
}

export function play(name: SoundName) {
  if (!soundEnabled()) return;
  if (
    typeof window !== "undefined" &&
    window.matchMedia?.("(prefers-reduced-motion: reduce)").matches
  ) {
    return;
  }

  const ctx = audio();
  if (!ctx) return;

  try {
    const now = ctx.currentTime;
    for (const tone of SOUNDS[name]) {
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      // A sine with a soft envelope: no click at either end, which is what
      // makes a short tone sound deliberate rather than like a glitch.
      osc.type = "sine";
      osc.frequency.value = tone.freq;

      const peak = tone.gain ?? 0.07;
      const start = now + tone.at;
      const end = start + tone.length;
      gain.gain.setValueAtTime(0.0001, start);
      gain.gain.exponentialRampToValueAtTime(peak, start + 0.012);
      gain.gain.exponentialRampToValueAtTime(0.0001, end);

      osc.connect(gain).connect(ctx.destination);
      osc.start(start);
      osc.stop(end + 0.02);
    }
  } catch {
    /* Audio is a courtesy; never let it interrupt the actual work. */
  }
}
