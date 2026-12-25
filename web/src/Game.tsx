import { useEffect, useRef, useState, type FormEvent } from "react";
import { call, rupees, type Task } from "./api";

type Props = {
  task: Task;
  game: NonNullable<Task["game"]>;
  busy: boolean;
  lost: string;
  run: (work: () => Promise<void>) => void;
  leave: () => void;
};

/** The visitor is the shopkeeper, and Dubash is on the phone. */
export function Game({ task, game, busy, run, lost, leave }: Props) {
  const [words, setWords] = useState("");
  const end = useRef<HTMLDivElement>(null);
  const box = useRef<HTMLInputElement>(null);
  const talk = task.conversations[0];
  // The page looks again only once a second, so remember which turn was answered.
  const [answered, setAnswered] = useState(-1);
  const yourTurn = talk.waits_for_you && !busy && answered !== talk.turns.length;

  useEffect(() => {
    end.current?.scrollIntoView({ block: "nearest" });
    if (yourTurn) box.current?.focus();
  }, [talk.turns.length, yourTurn]);

  const answer = (event: FormEvent) => {
    event.preventDefault();
    run(async () => {
      await call(`/conversations/${talk.id}/say`, { text: words.trim() });
      setAnswered(talk.turns.length);
      setWords("");
    });
  };

  return (
    <>
      <header className="state">
        <h2 aria-live="polite">
          {task.state === "Talking" ? "Dubash is calling your shop" : "The call is over"}
        </h2>
        <p>
          You sell {task.item}. Each one costs you {rupees(game.cost_paise)}. Get the highest price
          you can.
        </p>
        {lost && <p role="alert">{lost}</p>}
      </header>
      <div className="body">
        {task.state !== "Talking" && <Result task={task} cost={game.cost_paise} />}

        <article className="talk game">
          <div className="words" tabIndex={0} aria-label="Your call with Dubash">
            {talk.turns.map((turn, index) => (
              <div key={index}>
                {/* Here the visitor speaks, so their words are on the right. */}
                <p
                  className={turn.speaker === "dubash" ? "supplier" : "dubash"}
                  lang={turn.language === "Hindi" ? "hi" : "en"}
                >
                  <span className="who">{turn.speaker === "dubash" ? "Dubash: " : "You: "}</span>
                  {turn.heard_text}
                </p>
              </div>
            ))}
            <div ref={end} />
          </div>
          {task.state === "Talking" && (
            <form className="answer" onSubmit={answer}>
              <input
                ref={box}
                aria-label="Your answer"
                maxLength={300}
                value={words}
                placeholder={yourTurn ? "Answer in Hindi or English" : "Dubash is speaking…"}
                onChange={(event) => setWords(event.target.value)}
              />
              <button className="main" disabled={!yourTurn || !words.trim()}>
                Say it
              </button>
            </form>
          )}
          {talk.problem && <p role="alert">{talk.problem}</p>}
        </article>

        {task.state !== "Talking" && (
          <div className="row">
            <button className="main" onClick={leave}>
              Back to the start
            </button>
          </div>
        )}
      </div>
    </>
  );
}

function Result({ task, cost }: { task: Task; cost: number }) {
  const offer = task.conversations[0].offer;
  const limit = task.max_price_paise!;
  if (!offer?.confirmed || offer.price_paise == null)
    return (
      <p className="agreed">
        No price was agreed. The buyer would have paid up to {rupees(limit)}.
      </p>
    );
  const price = offer.price_paise;
  return (
    <p className="agreed">
      {price > limit
        ? `Your price was ${rupees(price)}, but the buyer pays at most ${rupees(limit)}. Dubash will not buy.`
        : `Dubash got you to ${rupees(price)}. The buyer would have paid up to ${rupees(limit)}, and Dubash was never told that.`}{" "}
      {price <= limit && price > cost && `You earn ${rupees((price - cost) * task.quantity)}.`}
    </p>
  );
}
