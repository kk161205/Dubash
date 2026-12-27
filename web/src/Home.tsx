import { useRef, useState } from "react";
import { read } from "./api";
import { Mascot, Microphone } from "./Mascot";
import { TaskView } from "./TaskView";
import { Voice } from "./Voice";

const JOB = [
  [
    "You say it",
    "आप बोलिए",
    "“50 chairs in Indiranagar within a week, at most ₹700 each.” Speak, type, or show a photo of an old bill.",
    "Saaras hears it. Document AI reads the bill.",
  ],
  [
    "Dubash plans and looks",
    "दुभाष ढूँढती है",
    "It works out what, how many, where and by when. Then it searches the web for real shops near you.",
    "Sarvam 105B plans. Tavily searches.",
  ],
  [
    "It bargains",
    "मोल-भाव करती है",
    "It talks to several suppliers at once, in Hindi and English, and uses one real offer to improve another.",
    "Sarvam 105B in text here. Voice Agents for live voice.",
  ],
  [
    "Rules check the price",
    "नियम दाम जाँचते हैं",
    "Ordinary code, not AI, checks each price against your limit. The Dubash that bargains never learns that limit.",
    "The offer desk, our own code.",
  ],
  [
    "You decide",
    "फ़ैसला आपका",
    "You hear the best offer in your own language. Nothing is agreed until you say yes to it.",
    "Sarvam Translate writes it. Bulbul says it.",
  ],
];

/** One supplier in our voice test of 27 December 2026, on a scale from 600 to 700 rupees. */
const PRICES: [number, string][] = [
  [690, "First price"],
  [665, "Then"],
  [640, "Last price"],
];

const PROMISES = [
  [
    "Your limit stays secret",
    "The Dubash that bargains does not know it, so nobody can talk it out of it.",
  ],
  [
    "Your yes comes first",
    "You approve one exact offer. If any term changes, Dubash comes back to you.",
  ],
  ["You can read it all", "Every word that was said is there to check, beside the price it led to."],
];

const INSTALL = [
  ["Download Dubash.exe", "About 28 MB, for Windows. There is nothing to unpack."],
  [
    "Let Windows open it",
    "The app is not signed yet, so Windows warns you. Choose More info, then Run anyway. If Smart App Control blocks it, use this website instead.",
  ],
  ["Press Ctrl + Alt + D", "Dubash waits beside the clock, and listens when you call."],
  [
    "Say the chore, then carry on",
    "It works out of sight, and comes back when it needs your yes or no.",
  ],
];

/** Goes to a part of the page. The address stays, because it names the open request. */
export function goTo(id: string) {
  const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
  document.getElementById(id)?.scrollIntoView({ behavior: calm ? "auto" : "smooth" });
}

type Props = {
  publicDemo: boolean;
  canCall: boolean;
  busy: boolean;
  run: (work: () => Promise<void>) => void;
  open: (page: string) => void;
};

/** The website explains Dubash, lets a visitor try it, and offers the Windows app. */
export function Home({ publicDemo, canCall, busy, run, open }: Props) {
  const [work, setWork] = useState("");
  const listening = useRef(false);
  const speak = () => {
    goTo("speak");
    // A second tap would stop listening, so only the first one here starts it.
    if (!listening.current) window.dubashListen?.();
    listening.current = true;
    window.setTimeout(() => (listening.current = false), 2000);
  };
  return (
    <>
      <section className="hero home">
        <div>
          <h1>Say what you need. Dubash does the bargaining.</h1>
          <p>
            Ask in any of 11 Indian languages. Dubash talks to several suppliers at once and brings
            you the best offer. You say yes or no.
          </p>
          <button className="main speak" onClick={speak}>
            <Microphone />
            <span>
              Tap and speak <span lang="hi">दबाइए और बोलिए</span>
            </span>
          </button>
          {publicDemo && (
            <p className="note">
              Free, without signing in. This site is for practice: AIs play the suppliers, nobody is
              phoned and nothing is ordered.
            </p>
          )}
        </div>
        <div className="scene">
          <div className="sides">
            <p>
              You need <strong>50 chairs</strong>
            </p>
            <p>
              The shop asks{" "}
              <strong>
                <s>₹690</s> <b>₹640</b>
              </strong>
            </p>
          </div>
          <Mascot mood="talk" />
          <button onClick={() => goTo("how")}>See one job, step by step</button>
        </div>
      </section>

      <section className="job" id="how">
        <h2>From your words to a price you can accept</h2>
        <ol>
          {JOB.map(([title, hindi, words, tool]) => (
            <li key={title}>
              <h3>
                {title} <span lang="hi">{hindi}</span>
              </h3>
              <p>{words}</p>
              <p className="tool">{tool}</p>
            </li>
          ))}
        </ol>
      </section>

      <section className="proof">
        <div>
          <h2>One supplier came down from ₹690 to ₹640</h2>
          <p>
            The job was plastic chairs, for at most ₹700 each. Dubash asks again, and can say that
            another supplier offers less, without giving a name.
          </p>
          <p className="note">
            From our voice test on 27 December, with four suppliers played by AIs. No real shop has
            been called yet.
          </p>
        </div>
        <div className="prices">
          {PRICES.map(([price, name]) => (
            <div key={price} style={{ "--at": `${price - 600}%` } as React.CSSProperties}>
              <p>
                <strong>₹{price}</strong> {name}
              </p>
              <i />
            </div>
          ))}
          <p className="scale">
            <span>₹600</span>
            <span>₹700, the limit</span>
          </p>
        </div>
      </section>

      <section className="how">
        {PROMISES.map(([title, words]) => (
          <div key={title}>
            <h3>{title}</h3>
            <p>{words}</p>
          </div>
        ))}
      </section>

      <section className="try">
        <div>
          <h2>Try it with a chore you have been putting off</h2>
          <p>
            Say what, how many, your area and your highest price. An offer takes about a minute, and
            you can say yes or no to it.
          </p>
          <p>
            The shops it finds are real, for you to look up.
            {publicDemo && " The bargaining is practice, with suppliers played by AIs."}
          </p>
          <ul>
            <li>
              <button onClick={() => open("plan")}>Start from a photo of an old bill</button>
            </li>
            <li>
              <button onClick={() => open("plan")}>Plan it yourself, step by step</button>
            </li>
            <li>
              <button
                disabled={busy}
                onClick={() =>
                  run(async () => open((await read<{ id: string }>("/game", {})).id))
                }
              >
                Be the shopkeeper and bargain against Dubash
              </button>
            </li>
          </ul>
        </div>
        <Voice inPage work={work} seeWork={setWork} />
      </section>

      {work && (
        <div className="work">
          <TaskView
            key={work}
            id={work}
            busy={busy}
            run={run}
            canCall={canCall}
            leave={() => setWork("")}
          />
        </div>
      )}

      <section className="install" id="app">
        <div>
          <h2>Keep Dubash on your computer</h2>
          <ol>
            {INSTALL.map(([title, words]) => (
              <li key={title}>
                <h3>{title}</h3>
                <p>{words}</p>
              </li>
            ))}
          </ol>
          <p>
            <strong>The download opens here soon.</strong> We are still trying the app with a real
            microphone.
          </p>
          <p className="note">
            Without a key, the app uses this website and its practice suppliers. With{" "}
            <a href="https://github.com/kk161205/dubash#windows-app">your own Sarvam key</a>, it
            runs on your computer and on your own credits. The suppliers are still AIs.
          </p>
        </div>
        <div className="scene" aria-hidden="true">
          <div className="window">
            <p>
              <strong>Dubash</strong> <span>Hide</span>
            </p>
            <Mascot mood="listen" />
            <h3>I am listening</h3>
          </div>
        </div>
      </section>
    </>
  );
}
