/**
 * The mark: a sheet of paper with a tick, and a spark.
 *
 * The paper is the answer script; the tick is the teacher's, not the AI's -
 * which is the whole claim of the product. The spark sits beside it rather
 * than on it: the AI assists, it does not do the approving.
 */
export function Logo({
  className = "h-9 w-9",
  tone = "brand",
}: {
  className?: string;
  tone?: "brand" | "white";
}) {
  const sheet = tone === "white" ? "#ffffff" : "#4c6cf5";
  const spark = tone === "white" ? "rgba(255,255,255,0.65)" : "#1b2b4d";
  return (
    <svg viewBox="0 0 40 40" className={className} role="img" aria-label="Evalu">
      <rect width="40" height="40" rx="11" fill={sheet} />
      <path
        d="M23 10h-8a2.5 2.5 0 0 0-2.5 2.5v15A2.5 2.5 0 0 0 15 30h10a2.5 2.5 0 0 0 2.5-2.5V14.5z"
        fill="rgba(255,255,255,0.22)"
        stroke="#fff"
        strokeWidth="1.8"
        strokeLinejoin="round"
      />
      <path d="M23 10v4.5h4.5" stroke="#fff" strokeWidth="1.8" strokeLinejoin="round" fill="none" />
      <path
        d="m16.5 21.5 2.6 2.6 5-5.4"
        stroke="#fff"
        strokeWidth="2.4"
        strokeLinecap="round"
        strokeLinejoin="round"
        fill="none"
      />
      <circle cx="31" cy="9" r="3.4" fill={spark} />
      <path
        d="M31 6.4v5.2M28.4 9h5.2"
        stroke={sheet === "#ffffff" ? "#4c6cf5" : "#fff"}
        strokeWidth="1.3"
        strokeLinecap="round"
      />
    </svg>
  );
}

export function Wordmark({ tone = "brand" }: { tone?: "brand" | "white" }) {
  return (
    <span className="flex items-center gap-2.5">
      <Logo className="h-9 w-9" tone={tone} />
      <span
        className={`font-display text-[17px] font-bold tracking-tight ${
          tone === "white" ? "text-white" : "text-ink-900"
        }`}
      >
        Evalu
        <span className={tone === "white" ? "text-brand-200" : "text-brand-500"}>
          .
        </span>
      </span>
    </span>
  );
}
