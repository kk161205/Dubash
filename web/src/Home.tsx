import { useEffect, useRef, useState } from "react";
import { JobCard } from "./Job";
import { labelsFor } from "./labels";
import { Icon, Mark } from "./Mark";

/** What happened in our test on the website on 28 December 2026: second, supplier, state, rupees.
 * The replay runs about seven times faster. */
const TEST: [number, number, string, number?][] = [
  [5, 0, "live", 720],
  [6, 0, "live", 700],
  [8, 0, "live", 680],
  [41, 0, "offer"],
  [42, 1, "live", 740],
  [42, 2, "live", 800],
  [44, 1, "live", 690],
  [44, 3, "busy"],
  [47, 2, "live", 780],
  [48, 1, "live", 650],
  [51, 2, "no_offer"],
  [56, 1, "offer"],
  [56, 3, "live"],
  [59, 3, "live", 690],
  [60, 3, "live", 665],
  [62, 3, "live", 640],
  [66, 3, "offer"],
];
const NAMES = ["Sharma Store", "City Traders", "Gupta Traders", "Verma Stores"];
const FASTER = 7;
// The comparison stays in sight for a moment before the answer.
const END = 80;
/** The second at which each step begins. The test ended before the last step. */
const BEGINS = [0, 3, 15, 66, END, END];

const STEPS = [
  [
    "Plan",
    "Your words, or an old bill, become an order: what, how many, where, by when.",
    "Saaras, Document AI, Sarvam 105B",
  ],
  [
    "Search",
    "When you ask, or after your yes, it finds real shops and writes a message for them.",
    "Tavily, Sarvam 105B",
  ],
  [
    "Bargain",
    "It uses one offer to improve another. For now, AIs play the suppliers.",
    "Sarvam 105B",
  ],
  [
    "Compare",
    "Ordinary code compares the full cost, with GST, delivery and what you insist on.",
    "Our own code",
  ],
  [
    "Decide",
    "You get the result in your language, and answer yes or no.",
    "Sarvam Translate, Bulbul",
  ],
  [
    "Confirm",
    "It repeats the terms to the supplier, then gives you the order to copy.",
    "Sarvam 105B, our own code",
  ],
];

const INSTALL = [
  ["Download Dubash.exe", "About 28 MB. There is nothing to unpack."],
  [
    "Let Windows open it",
    "It is not signed yet, so choose More info, then Run anyway. If Smart App Control blocks it, use this website.",
  ],
  ["Press Ctrl + Alt + D", "Say the chore, then carry on with your work."],
];

/** One screen without scrolling: what Dubash is, a real test played again, and its six steps. */
export function Home({ open }: { open: (page: string) => void }) {
  const [second, setSecond] = useState(() =>
    matchMedia("(prefers-reduced-motion: reduce)").matches ? END : 0,
  );
  // A step that the person has picked. The replay waits there.
  const [picked, setPicked] = useState<number>();
  const over = second >= END;
  useEffect(() => {
    if (over || picked !== undefined) return;
    const timer = window.setTimeout(() => setSecond(second + 1), 1000 / FASTER);
    return () => window.clearTimeout(timer);
  }, [second, over, picked]);
  const step = picked ?? BEGINS.findLastIndex((begin, index) => index < 5 && second >= begin);
  const install = useRef<HTMLDialogElement>(null);

  return (
    <>
      <div className="front">
        <section className="hero">
          <h1>Say what you need. Dubash does the buying work.</h1>
          <p>
            An AI procurement agent. It plans, finds shops, bargains and compares. You make one
            decision, in any of 11 Indian languages.
          </p>
          <div className="row">
            <button className="main" onClick={() => open("agent")}>
              Open Dubash <Icon name="next" />
            </button>
            <button onClick={() => install.current?.showModal()}>Windows app</button>
          </div>
          <p className="quiet proof">
            Sealed tests with AI suppliers: right choice in <strong>36 of 36</strong> jobs, about
            half of the possible savings won.
          </p>
        </section>
        <Replay
          second={second}
          still={over || picked !== undefined}
          again={() => {
            setPicked(undefined);
            setSecond(0);
          }}
        />
      </div>

      <ol className="steps" aria-label="From a need to a confirmed order">
        {STEPS.map(([title, words, tool], index) => (
          <li key={title} aria-current={index === step ? "step" : undefined}>
            <button
              onClick={() => {
                setPicked(index);
                setSecond(BEGINS[index]);
              }}
            >
              {title}
            </button>
            <div>
              <p>{words}</p>
              <small>{tool}</small>
            </div>
          </li>
        ))}
      </ol>

      <dialog ref={install} className="install" aria-label="Windows app">
        <h2>Keep it on your computer</h2>
        <p>
          <strong>The Windows download opens here soon.</strong> We are still trying the app with a
          real microphone.
        </p>
        <ol>
          {INSTALL.map(([title, words]) => (
            <li key={title}>
              <h3>{title}</h3>
              <p className="quiet">{words}</p>
            </li>
          ))}
        </ol>
        <p className="quiet">
          Without a key, the app uses this website. With{" "}
          <a href="https://github.com/kk161205/dubash#windows-app">your own Sarvam key</a>, it runs
          on your computer. The suppliers are AIs in both.
        </p>
        <button onClick={() => install.current?.close()}>Close</button>
      </dialog>
    </>
  );
}

type ReplayProps = { second: number; still: boolean; again: () => void };

/** The agent's own screen, with a real test played again. */
function Replay({ second, still, again }: ReplayProps) {
  const over = second >= END;
  const label = labelsFor("English");
  const rows = NAMES.map((name, who) => {
    const past = TEST.filter(([when, one]) => one === who && when <= second);
    return {
      name,
      state: past.at(-1)?.[2] ?? "waiting",
      prices: past.flatMap(([, , , price]) => (price ? [price * 100] : [])),
    };
  });
  return (
    <section className="stage" aria-label="A request in Dubash">
      <div className="screen">
        <header>
          <small>Real test, 28 December. Suppliers are AIs.</small>
          <button className="bare" onClick={again} disabled={!still}>
            Replay
          </button>
        </header>
        <p className="mine">
          I need 50 plastic chairs in Indiranagar by 3 January, at most ₹700 each
        </p>
        <div className="hers">
          <Mark mood={over ? "rest" : "work"} />
          <div>
            <JobCard
              title="50 plastic chairs, at most ₹700 each"
              stages={[
                second < 3 ? "now" : "done",
                second < 3 ? "next" : second < 15 ? "now" : "done",
                second < 3 ? "next" : second < 66 ? "now" : "done",
                second < 66 ? "next" : over ? "done" : "now",
                over ? "now" : "next",
                "next",
              ]}
              shops={second < 15 ? label.looking : label.many.replace("#", "4")}
              rows={rows}
              limit={70000}
              best={over ? NAMES[3] : undefined}
              label={label}
            />
            {/* It keeps its place, so that the page does not jump when it appears. */}
            <p className="result" data-shown={over}>
              <strong>Verma Stores is best at ₹640.</strong>{" "}
              <span className="wide">All 50 come to ₹32,000, and nothing is agreed yet.</span> Shall
              I go ahead?
            </p>
          </div>
        </div>
      </div>
    </section>
  );
}
