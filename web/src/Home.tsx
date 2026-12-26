import { useState } from "react";
import { read } from "./api";
import { Stall } from "./Stall";
import { TaskView } from "./TaskView";
import { Voice } from "./Voice";

const HOW = [
  [
    "It talks while you wait",
    "Dubash opens a separate conversation with each supplier, all at once. You can read every one as it happens.",
  ],
  [
    "Your limit stays secret",
    "Dubash's voice never learns the most you will pay, so nobody can talk it out of it.",
  ],
  [
    "Real offers do the pushing",
    "When one supplier gives a good price, Dubash tells the others about it and asks for better.",
  ],
  [
    "You make the deal",
    "You see every word that was said. Nothing is bought or booked until you approve one exact offer.",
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
          <p>
            Tell it what you need. It finds suppliers, bargains with four at the same time in Hindi
            and English, and comes back with one offer for you to accept or refuse.
          </p>
          {publicDemo && (
            <p>
              Free to try, without signing in. On this website an AI plays each supplier, with its
              own prices, and nobody is phoned. Leave out private details, such as phone numbers.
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
            and speak. It works out of sight, and comes back only when it needs your yes or no.
          </p>
        </div>
        <div>
          <h2>Want to check each step?</h2>
          <p>Change the plan, choose the suppliers, or start from a bill that you paid before.</p>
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
