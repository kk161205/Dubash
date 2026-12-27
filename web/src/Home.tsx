import { useEffect, useState } from "react";
import { JobCard, OfferCard } from "./Job";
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
const END = 67;

const STEPS = [
  ["You say it", "Speak, type, or show a photo of an old bill.", "Saaras, Document AI"],
  ["Dubash looks", "It plans the job and finds real shops near you.", "Sarvam 105B, Tavily"],
  [
    "It bargains",
    "It asks several suppliers at once, and uses one offer to improve another.",
    "Sarvam 105B",
  ],
  [
    "Rules check it",
    "Ordinary code checks each price. The AI that bargains never learns your limit.",
    "Our own code",
  ],
  ["You decide", "Nothing is agreed until you say yes to one exact offer.", "Bulbul, Translate"],
];

const INSTALL = [
  ["Download Dubash.exe", "About 28 MB. There is nothing to unpack."],
  [
    "Let Windows open it",
    "It is not signed yet, so choose More info, then Run anyway. If Smart App Control blocks it, use this website.",
  ],
  ["Press Ctrl + Alt + D", "Say the chore, then carry on with your work."],
];

/** Goes to a part of the page. The address stays, because it names the open page. */
export function goTo(id: string) {
  const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
  document.getElementById(id)?.scrollIntoView({ behavior: calm ? "auto" : "smooth" });
}

/** The website explains Dubash on one short page. The work happens on the page of the agent. */
export function Home({ open }: { open: (page: string) => void }) {
  return (
    <>
      <section className="hero">
        <h1>Say what you need. Dubash does the bargaining.</h1>
        <div>
          <p>
            Ask in any of 11 Indian languages. Dubash talks to several suppliers at once and brings
            you the best offer. You say yes or no.
          </p>
          <button className="main" onClick={() => open("agent")}>
            Open Dubash <Icon name="next" />
          </button>
        </div>
      </section>
      <Replay />

      <section className="part" id="how">
        <h2>How it works</h2>
        <ol className="steps">
          {STEPS.map(([title, words, tool]) => (
            <li key={title}>
              <h3>{title}</h3>
              <p>{words}</p>
              <small>{tool}</small>
            </li>
          ))}
        </ol>
      </section>

      <section className="part install" id="app">
        <div>
          <h2>Keep it on your computer</h2>
          <p>
            <strong>The Windows download opens here soon.</strong> We are still trying the app with
            a real microphone.
          </p>
          <p className="quiet">
            Without a key, the app uses this website. With{" "}
            <a href="https://github.com/kk161205/dubash#windows-app">your own Sarvam key</a>, it
            runs on your computer. The suppliers are AIs in both.
          </p>
        </div>
        <ol>
          {INSTALL.map(([title, words]) => (
            <li key={title}>
              <h3>{title}</h3>
              <p className="quiet">{words}</p>
            </li>
          ))}
        </ol>
      </section>
    </>
  );
}

/** The agent's own screen, with a real test played again. */
function Replay() {
  const [second, setSecond] = useState(() =>
    matchMedia("(prefers-reduced-motion: reduce)").matches ? END : 0,
  );
  const over = second >= END;
  useEffect(() => {
    if (over) return;
    const timer = window.setTimeout(() => setSecond(second + 1), 1000 / FASTER);
    return () => window.clearTimeout(timer);
  }, [second, over]);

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
          <small>A test on this website on 28 December. AIs played the suppliers.</small>
          <button className="bare" onClick={() => setSecond(0)} disabled={!over}>
            Play again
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
              shops={second < 15 ? label.looking : label.many.replace("#", "4")}
              rows={rows}
              limit={70000}
              best={over ? NAMES[3] : undefined}
              label={label}
            />
            {/* It keeps its place, so that the page does not jump when it appears. */}
            <div className="result" data-shown={over}>
              <p>The best offer is from Verma Stores. Nothing is agreed yet. Shall I go ahead?</p>
              <OfferCard
                deal={{
                  supplier: "Verma Stores",
                  price_paise: 64000,
                  quantity: 50,
                  total_paise: 3200000,
                  delivery_date: "2027-01-03",
                  job: "buy",
                }}
                label={label}
              />
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}
