export type Mood = "rest" | "listen" | "talk" | "ask" | "done";

/** Left and right arm. The rest of the letter stays the same in every mood. */
const ARMS: Record<Mood, [string, string]> = {
  rest: ["M98 222q-22 20-24 46", "M318 222q22 20 24 46"],
  listen: ["M98 222q-22 20-24 46", "M318 222q44-6 40-54"],
  talk: ["M98 222q-34 4-56-22", "M318 222q34 4 56-22"],
  ask: ["M98 222q-22 20-24 46", "M318 222q30 12 60-6"],
  done: ["M98 222q-34-14-36-58", "M318 222q34-14 36-58"],
};
const LETTER = "M124 70h66c88 0 140 54 140 124s-52 124-140 124h-66q-32 0-32-32V102q0-32 32-32z";
const INSIDE = "M160 116h30c56 0 90 30 90 78s-34 78-90 78h-30q-20 0-20-20V136q0-20 20-20z";

function Head({ mood }: { mood: Mood }) {
  return (
    <>
      <path d={LETTER} fill="var(--blue)" />
      <path d={INSIDE} fill="#fff" />
      {mood === "done" ? (
        <path className="stroke" d="M164 185q16-22 32 0M220 185q16-22 32 0" />
      ) : (
        <g className="eyes">
          <ellipse cx="180" cy="178" rx="13.6" ry="17" />
          <ellipse cx="236" cy="178" rx="13.6" ry="17" />
        </g>
      )}
      {mood === "talk" ? (
        <path className="mouth" d="M186 216h44q0 28-22 28t-22-28z" />
      ) : (
        <path className="stroke" d={mood === "done" ? "M188 220q20 22 40 0" : "M194 224q14 11 28 0"} />
      )}
    </>
  );
}

/** Dubash herself: the first letter of her name, with a face. Her arms show what she is doing. */
export function Mascot({ mood = "rest" }: { mood?: Mood }) {
  const [left, right] = ARMS[mood];
  return (
    <svg className="mascot" data-mood={mood} viewBox="24 56 368 312" aria-hidden="true">
      <path className="legs" d="M158 300v52M232 300v52" />
      <g className="body">
        <path className="arm left" d={left} />
        <path className="arm right" d={right} />
        <Head mood={mood} />
      </g>
    </svg>
  );
}

/** Only the letter, for the top of the page. */
export function Logo() {
  return (
    <svg className="mascot logo" viewBox="78 60 266 268" aria-hidden="true">
      <Head mood="rest" />
    </svg>
  );
}

export function Microphone() {
  return (
    <svg className="microphone" viewBox="0 0 24 24" aria-hidden="true">
      <rect x="9" y="3" width="6" height="11" rx="3" />
      <path d="M5.5 11.5a6.5 6.5 0 0 0 13 0M12 18v3" />
    </svg>
  );
}
