export type Mood = "rest" | "listen" | "work" | "done";

/** Two sides. They are apart while Dubash bargains, and one circle when they agree. */
export function Mark({ mood = "rest" }: { mood?: Mood }) {
  return (
    <svg className="mark" data-mood={mood} viewBox="0 0 26 26" aria-hidden="true">
      <path d="M12 2v22a11 11 0 0 1 0-22Z" />
      <path d="M14 2v22a11 11 0 0 0 0-22Z" />
    </svg>
  );
}

const LINES = {
  microphone:
    "M12 3a3 3 0 0 0-3 3v5a3 3 0 0 0 6 0V6a3 3 0 0 0-3-3ZM5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V21",
  send: "M12 19V5M6 11l6-6 6 6",
  next: "M5 12h14M13 6l6 6-6 6",
  photo:
    "M4 16.5V7a2 2 0 0 1 2-2h12a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2.5l4.5-4 3.5 3 3-2.5 5 4M15.5 9.2h.01",
  sound: "M5 10v4h3l4 3.5v-11L8 10H5ZM15.5 9.5a3.5 3.5 0 0 1 0 5M18 7a7 7 0 0 1 0 10",
};

export const Icon = ({ name }: { name: keyof typeof LINES }) => (
  <svg className="icon" viewBox="0 0 24 24" aria-hidden="true">
    <path d={LINES[name]} />
  </svg>
);
