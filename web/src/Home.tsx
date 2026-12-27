import { useState } from "react";
import { read } from "./api";
import { Stall } from "./Stall";
import { TaskView } from "./TaskView";
import { Voice } from "./Voice";

/** The whole job at a glance, for a visitor who will not scroll. */
const STEPS = [
  ["Say what you want to buy or repair", "बोलिए, क्या खरीदना या ठीक कराना है"],
  ["Dubash bargains with several suppliers", "दुभाष कई सप्लायरों से मोल-भाव करती है"],
  ["You hear the best offer, and say yes or no", "सबसे अच्छा दाम सुनिए, फिर हाँ या ना कहिए"],
];

const HOW = [
  [
    "Speak your own language",
    "Ask in Hindi, English, Bengali, Gujarati, Kannada, Malayalam, Marathi, Odia, Punjabi, Tamil or Telugu. Dubash answers aloud in the same one.",
  ],
  [
    "It finds real shops",
    "Name your area, and it searches the web for shops there. You get the phone number and the page it came from, to check before you call.",
  ],
  [
    "It bargains while you wait",
    "Dubash talks to several suppliers at once, and follows them from Hindi to English and back. If one is busy, it goes back to them by itself. Here that wait is cut short.",
  ],
  [
    "Real offers do the pushing",
    "When one supplier gives a good price, Dubash tells the others about it, without a name, and asks for better.",
  ],
  [
    "Your limit stays secret",
    "The Dubash that bargains never learns the most you will pay, so nobody can talk it out of it.",
  ],
  [
    "You make the deal",
    "You can read every word that was said. Nothing is bought or booked until you say yes to one exact offer.",
  ],
];

type Props = {
  publicDemo: boolean;
  canCall: boolean;
  busy: boolean;
  run: (work: () => Promise<void>) => void;
  open: (page: string) => void;
};

/** The website opens on the same assistant as the Windows app. */
export function Home({ publicDemo, canCall, busy, run, open }: Props) {
  const [work, setWork] = useState("");
  return (
    <>
      <section className="hero home">
        <h1>Say it once. Dubash gets you the better price.</h1>
        <div>
          <ol className="three">
            {STEPS.map(([english, hindi]) => (
              <li key={english}>
                <strong>{english}</strong>
                <span lang="hi">{hindi}</span>
              </li>
            ))}
          </ol>
          {publicDemo && (
            <p>
              Free, without signing in. This is practice: AIs play the suppliers, nobody is phoned
              and nothing is really ordered.
            </p>
          )}
          <Stall />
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

      <section className="how">
        {HOW.map(([title, words]) => (
          <div key={title}>
            <h3>{title}</h3>
            <p>{words}</p>
          </div>
        ))}
      </section>

      <section className="lives">
        <div>
          <h2>It can live in your computer too</h2>
          <p>
            The Windows app is the same Dubash without a web page. Press Ctrl+Alt+D in any program
            and speak. It works out of sight, and comes back only when it needs your yes or no. You
            cannot download it here yet.
          </p>
        </div>
        <div>
          <h2>Want to check each step?</h2>
          <p>
            Change the plan, bring your own suppliers from an Excel or CSV file, or start from a
            photo of an old bill and look for the same thing for less.
          </p>
          <button onClick={() => open("plan")}>Plan it yourself</button>
        </div>
      </section>

      <section className="play">
        <div>
          <h2>Think you can out-bargain Dubash?</h2>
          <p>
            Be the shopkeeper. Dubash calls your shop to buy for someone else. Get the highest price
            you can, in Hindi or English, then see what the buyer would have paid.
          </p>
        </div>
        <button
          disabled={busy}
          onClick={() => run(async () => open((await read<{ id: string }>("/game", {})).id))}
        >
          Answer the call
        </button>
      </section>
    </>
  );
}
