"use client";

/**
 * The public homepage.
 *
 * It makes one argument, in order: marking is slow and inconsistent; AI can
 * read and propose; a teacher still decides. Every claim on this page is
 * something the product actually does - there is no feature here that the
 * Evaluate screen cannot demonstrate in a minute.
 */
import Link from "next/link";

import { Logo, Wordmark } from "@/components/Logo";
import { Reveal } from "@/components/Reveal";

export default function HomePage() {
  return (
    <div className="relative min-h-screen overflow-x-hidden bg-canvas">
      <div aria-hidden className="aurora" />

      <Header />

      <main className="relative z-10">
        <Hero />
        <Why />
        <Different />
        <How />
        <Closing />
      </main>

      <Footer />
    </div>
  );
}

/* --------------------------------------------------------------- chrome */

function Header() {
  return (
    <header className="relative z-20 mx-auto flex max-w-6xl items-center justify-between px-5 py-5 sm:px-8">
      <Wordmark />
      <nav className="flex items-center gap-1 sm:gap-2">
        {[
          { href: "#why", label: "Why" },
          { href: "#different", label: "Different" },
          { href: "#how", label: "How" },
        ].map((item) => (
          <a
            key={item.href}
            href={item.href}
            className="hidden min-h-11 items-center rounded-full px-4 py-2 text-sm text-ink-600 transition-colors hover:bg-white/60 hover:text-ink-900 sm:block"
          >
            {item.label}
          </a>
        ))}
        <Link
          href="/login"
          className="ml-1 inline-flex min-h-11 items-center rounded-full bg-ink-900 px-5 py-2 text-sm font-medium text-white shadow-soft transition-all duration-200 hover:-translate-y-px hover:bg-ink-800 hover:shadow-lift"
        >
          Teacher sign in
        </Link>
      </nav>
    </header>
  );
}

function Footer() {
  return (
    <footer className="relative z-10 mx-auto max-w-6xl px-5 py-12 sm:px-8">
      <div className="rule-fade mb-8" />
      <div className="flex flex-wrap items-center justify-between gap-4">
        <Wordmark />
        <p className="text-xs text-ink-400">
          AI assists. The teacher decides. Hindi and English.
        </p>
      </div>
    </footer>
  );
}

/* ----------------------------------------------------------------- hero */

function Hero() {
  return (
    <section className="mx-auto max-w-6xl px-5 pb-20 pt-10 sm:px-8 sm:pt-16">
      <div className="grid items-center gap-12 lg:grid-cols-[1.05fr_1fr]">
        <div>
          <Reveal>
            <span className="inline-flex items-center gap-2 rounded-full border border-white/70 bg-white/60 px-3.5 py-1.5 text-xs font-medium text-ink-600 backdrop-blur">
              <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" />
              हिन्दी और English — both marked the same way
            </span>
          </Reveal>

          <Reveal delay={60}>
            <h1 className="mt-6 font-display text-[2.6rem] font-bold leading-[1.06] tracking-tight text-ink-900 sm:text-6xl">
              Mark a paper
              <br />
              in minutes,
              <br />
              <span className="bg-gradient-to-r from-brand-600 to-brand-400 bg-clip-text text-transparent">
                not evenings.
              </span>
            </h1>
          </Reveal>

          <Reveal delay={130}>
            <p className="mt-6 max-w-lg text-[17px] leading-relaxed text-ink-500">
              Upload a question paper and a student&rsquo;s script &mdash; or
              one file with both. The AI reads the handwriting, marks each
              answer against its question, and shows you the exact words it
              credited. You change what&rsquo;s wrong and approve.
            </p>
          </Reveal>

          <Reveal delay={200}>
            <div className="mt-9 flex flex-wrap items-center gap-3">
              <Link
                href="/login"
                className="rounded-full bg-ink-900 px-7 py-3.5 text-[15px] font-medium text-white shadow-lift transition-all duration-200 hover:-translate-y-0.5 hover:bg-ink-800"
              >
                Start marking
              </Link>
              <a
                href="#how"
                className="rounded-full border border-ink-200 bg-white/70 px-7 py-3.5 text-[15px] font-medium text-ink-800 backdrop-blur transition-all duration-200 hover:-translate-y-0.5 hover:bg-white"
              >
                See how it works
              </a>
            </div>
          </Reveal>
        </div>

        <Reveal delay={160}>
          <HeroCard />
        </Reveal>
      </div>
    </section>
  );
}

/** A real result, in the shape the product actually renders it. */
function HeroCard() {
  const rows = [
    {
      n: "1",
      verdict: "Correct",
      tone: "bg-emerald-50 text-emerald-700 ring-emerald-600/20",
      mark: "10 / 10",
      quote: "समाजीकरण वह प्रक्रिया है जिसके द्वारा…",
    },
    {
      n: "2",
      verdict: "Partly correct",
      tone: "bg-amber-50 text-amber-800 ring-amber-600/20",
      mark: "6 / 10",
      quote: "Reference group is a group one compares…",
    },
    {
      n: "3",
      verdict: "Incorrect",
      tone: "bg-red-50 text-red-700 ring-red-600/20",
      mark: "0 / 5",
      quote: "उत्तर अप्रासंगिक है।",
    },
  ];
  return (
    <div className="glass animate-drift rounded-3xl p-5 sm:p-6">
      <div className="flex items-center justify-between">
        <p className="font-display text-sm font-semibold text-ink-900">
          Sociology mid-term
        </p>
        <p className="font-display text-lg font-bold tabular-nums text-ink-900">
          16<span className="text-ink-300"> / 25</span>
        </p>
      </div>

      <div className="mt-4 space-y-2.5">
        {rows.map((row, index) => (
          <div
            key={row.n}
            className="animate-fade-up rounded-xl border border-white/70 bg-white/75 px-4 py-3"
            style={{ animationDelay: `${300 + index * 110}ms` }}
          >
            <div className="flex items-center justify-between gap-3">
              <span className="flex items-center gap-2">
                <span className="text-xs font-semibold text-ink-400">
                  Q{row.n}
                </span>
                <span
                  className={`rounded-full px-2 py-0.5 text-[11px] font-medium ring-1 ring-inset ${row.tone}`}
                >
                  {row.verdict}
                </span>
              </span>
              <span className="text-sm font-semibold tabular-nums text-ink-900">
                {row.mark}
              </span>
            </div>
            <p className="mt-1.5 truncate border-l-2 border-ink-200 pl-2 text-xs text-ink-500">
              {row.quote}
            </p>
          </div>
        ))}
      </div>

      <div
        className="mt-4 animate-fade-up rounded-xl bg-ink-900 px-4 py-3 text-center text-sm font-medium text-white"
        style={{ animationDelay: "650ms" }}
      >
        Approve these marks
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ why */

function Why() {
  const problems = [
    {
      stat: "4–6 hrs",
      label: "per batch of scripts",
      body: "Marking a cohort by hand is an evening's work, repeated every assessment.",
    },
    {
      stat: "Drifts",
      label: "between the 1st and the 50th",
      body: "The same answer scores differently at 9pm than it did at 2pm. Nobody intends it; everybody does it.",
    },
    {
      stat: "Thin",
      label: "feedback per student",
      body: "A number and a tick is what time allows. The student learns their mark, not their gap.",
    },
  ];
  return (
    <section id="why" className="relative mx-auto max-w-6xl px-5 py-20 sm:px-8">
      <Reveal>
        <p className="text-xs font-semibold uppercase tracking-[0.16em] text-brand-600">
          Why AI-assisted evaluation
        </p>
        <h2 className="mt-3 max-w-2xl font-display text-3xl font-bold leading-tight text-ink-900 sm:text-[2.6rem]">
          The problem isn&rsquo;t that teachers mark badly.
          <span className="text-ink-400"> It&rsquo;s that marking doesn&rsquo;t scale.</span>
        </h2>
      </Reveal>

      <div className="mt-12 grid gap-5 md:grid-cols-3">
        {problems.map((item, index) => (
          <Reveal key={item.stat} delay={index * 80}>
            <div className="glass h-full rounded-2xl p-6">
              <p className="font-display text-3xl font-bold text-ink-900">
                {item.stat}
              </p>
              <p className="mt-1 text-xs font-medium uppercase tracking-wide text-brand-600">
                {item.label}
              </p>
              <p className="mt-3 text-[15px] leading-relaxed text-ink-500">
                {item.body}
              </p>
            </div>
          </Reveal>
        ))}
      </div>
    </section>
  );
}

/* ------------------------------------------------------------ different */

function Different() {
  const points = [
    {
      title: "It shows its working",
      body: "Every mark lists the points the answer had to make and quotes the exact words that earned each one. A point with nothing to quote is not credited — the schema refuses it.",
    },
    {
      title: "It cannot overrule you",
      body: "The AI proposes. Nothing is final until a teacher presses Approve. Change any mark and the AI's original stays on record, so you can always see what it said first.",
    },
    {
      title: "It never guesses at a student's cost",
      body: "Unreadable handwriting is flagged, never marked down. An unanswered question is marked “no answer found”, not “wrong”. Those are different claims and we keep them different.",
    },
    {
      title: "Hindi and English, equally",
      body: "हिन्दी, English, or both in one answer. A student writing in Hindi who uses English technical terms is using the subject's vocabulary — it's credited, not penalised.",
    },
    {
      title: "You see what it costs",
      body: "Every call is logged with its tokens and an estimated cost, labelled an estimate rather than dressed up as a bill.",
    },
    {
      title: "Your paper is never overwritten",
      body: "The file you upload is stored once and never modified. Every mark can be checked against the original scan.",
    },
  ];
  return (
    <section id="different" className="relative py-20">
      <div className="relative mx-auto max-w-6xl px-5 sm:px-8">
        <div className="relative overflow-hidden rounded-[2rem] bg-ink-900 px-6 py-16 sm:px-12">
          <div
            aria-hidden
            className="pointer-events-none absolute -right-32 -top-32 h-[32rem] w-[32rem] rounded-full bg-brand-500/25 blur-3xl"
          />
          <div
            aria-hidden
            className="pointer-events-none absolute -bottom-40 -left-24 h-[28rem] w-[28rem] rounded-full bg-brand-400/15 blur-3xl"
          />

          <div className="relative">
            <Reveal>
              <p className="text-xs font-semibold uppercase tracking-[0.16em] text-brand-300">
                How this is different
              </p>
              <h2 className="mt-3 max-w-2xl font-display text-3xl font-bold leading-tight text-white sm:text-[2.6rem]">
                Most tools ask you to trust a number.
                <span className="text-brand-300"> This one shows you the evidence.</span>
              </h2>
            </Reveal>

            <div className="mt-12 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
              {points.map((point, index) => (
                <Reveal key={point.title} delay={index * 60}>
                  <div className="glass-dark h-full rounded-2xl p-6">
                    <h3 className="font-display text-[15px] font-semibold text-white">
                      {point.title}
                    </h3>
                    <p className="mt-2 text-sm leading-relaxed text-white/65">
                      {point.body}
                    </p>
                  </div>
                </Reveal>
              ))}
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}

/* ------------------------------------------------------------------ how */

function How() {
  const steps = [
    {
      n: "01",
      title: "Upload",
      body: "A question paper and a script, or one PDF holding both. Hindi, English, handwritten or printed.",
    },
    {
      n: "02",
      title: "Watch it read",
      body: "Pages are read in batches with a live progress bar — “reading pages 7–9 of 58”, then “marked question 4”. A long booklet is watchable, not a blank screen.",
    },
    {
      n: "03",
      title: "Review the evidence",
      body: "Each answer gets a verdict, a mark, the feedback, and the quoted spans behind it. Click any mark to change it.",
    },
    {
      n: "04",
      title: "Approve",
      body: "One button. Until you press it, nothing is final — and after it, the marks are locked and recorded with your name.",
    },
  ];
  return (
    <section id="how" className="relative mx-auto max-w-6xl px-5 py-20 sm:px-8">
      <Reveal>
        <p className="text-xs font-semibold uppercase tracking-[0.16em] text-brand-600">
          How it works
        </p>
        <h2 className="mt-3 font-display text-3xl font-bold text-ink-900 sm:text-[2.6rem]">
          Four steps. No setup.
        </h2>
        <p className="mt-3 max-w-xl text-[15px] text-ink-500">
          No rubric authoring, no department configuration, no student
          registry. Upload and go.
        </p>
      </Reveal>

      <div className="mt-12 grid gap-5 sm:grid-cols-2">
        {steps.map((step, index) => (
          <Reveal key={step.n} delay={index * 70}>
            <div className="glass group h-full rounded-2xl p-6 transition-all duration-300 hover:-translate-y-1">
              <span className="font-display text-sm font-bold text-brand-500">
                {step.n}
              </span>
              <h3 className="mt-2 font-display text-lg font-semibold text-ink-900">
                {step.title}
              </h3>
              <p className="mt-2 text-[15px] leading-relaxed text-ink-500">
                {step.body}
              </p>
            </div>
          </Reveal>
        ))}
      </div>
    </section>
  );
}

/* -------------------------------------------------------------- closing */

function Closing() {
  return (
    <section className="mx-auto max-w-6xl px-5 pb-10 sm:px-8">
      <Reveal>
        <div className="glass relative overflow-hidden rounded-[2rem] px-6 py-14 text-center sm:px-12">
          <Logo className="mx-auto h-12 w-12" />
          <h2 className="mt-6 font-display text-3xl font-bold text-ink-900 sm:text-4xl">
            Mark your next paper tonight.
          </h2>
          <p className="mx-auto mt-3 max-w-md text-[15px] text-ink-500">
            Sign in, upload, approve. The marks are yours either way &mdash;
            the AI just gets you to them faster.
          </p>
          <Link
            href="/login"
            className="mt-8 inline-block rounded-full bg-ink-900 px-8 py-3.5 text-[15px] font-medium text-white shadow-lift transition-all duration-200 hover:-translate-y-0.5 hover:bg-ink-800"
          >
            Teacher sign in
          </Link>
        </div>
      </Reveal>
    </section>
  );
}
