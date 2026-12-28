import { useEffect, useRef, useState } from "react";
import { Game } from "./Game";
import { labelsFor } from "./labels";
import { AskShops, OrderCard } from "./Order";
import {
  call,
  clock,
  day,
  read,
  rupees,
  type Conversation,
  type Offer,
  type Shop,
  type Task,
} from "./api";

const HEADINGS: Record<string, string> = {
  AwaitingPlanApproval: "Your list is ready to call",
  Talking: "Dubash is talking to them",
  AwaitingDealApproval: "The offers are in. You decide.",
  NoGoodOffer: "No offer met your terms",
  Confirming: "Dubash is confirming the deal",
  Agreed: "The deal is agreed",
  Cancelled: "You cancelled this task",
};
const ENDINGS: Record<string, string> = {
  offer: "Finished",
  no_offer: "No offer",
  busy: "Busy",
  human: "Wants to talk to you",
  recording_refused: "Refused recording. Nothing was kept.",
};
const RUNNING = ["Talking", "Confirming"];

type Props = {
  id: string;
  busy: boolean;
  run: (work: () => Promise<void>) => void;
  leave: () => void;
  canCall: boolean;
};

export function TaskView({ id, busy, run, leave, canCall }: Props) {
  const [task, setTask] = useState<Task>();
  const [lost, setLost] = useState("");
  const [round, setRound] = useState(0);

  useEffect(() => {
    let timer = 0;
    let stopped = false;
    const look = async () => {
      try {
        const next = await read<Task>(`/tasks/${id}`);
        if (stopped) return;
        setTask(next);
        setLost("");
        // The report is written just after the talks end.
        const waiting =
          !next.report && ["AwaitingDealApproval", "NoGoodOffer"].includes(next.state);
        if (
          RUNNING.includes(next.state) ||
          waiting ||
          next.conversations.some((c) => c.state === "live")
        )
          timer = window.setTimeout(look, 1000);
        else if (
          ["AwaitingDealApproval", "NoGoodOffer"].includes(next.state) &&
          next.follow_ups.length
        )
          timer = window.setTimeout(look, 3000);
      } catch (problem) {
        if (stopped) return;
        setLost((problem as Error).message);
        timer = window.setTimeout(look, 3000);
      }
    };
    look();
    return () => {
      stopped = true;
      window.clearTimeout(timer);
    };
  }, [id, round]);

  if (!task)
    return (
      <p role={lost ? "alert" : "status"}>
        {lost || "Loading…"} {lost && <button onClick={leave}>Start a new task</button>}
      </p>
    );

  if (task.game)
    return <Game task={task} game={task.game} busy={busy} run={run} lost={lost} leave={leave} />;
  // Only a game hides it.
  // Without a highest price, no price is above it.
  const limit = task.max_price_paise ?? Infinity;

  const act = (path: string, body: object = {}) =>
    run(async () => {
      await call(path, body);
      setRound(round + 1);
    });
  const owner = (offer: string) => task.conversations.find((c) => c.offer?.id === offer);
  const best = task.good_offers.map(owner).filter((c) => c !== undefined);
  const closest = task.closest_offer ? owner(task.closest_offer) : undefined;
  const cost = closest?.offer?.all_in_paise ?? closest?.offer?.price_paise ?? 0;
  const confirmed = task.conversations.filter((c) => c.kind === "confirm").pop();
  const agreed =
    task.state === "Agreed"
      ? // A supplier may have been called twice. The newest offer is the one that was agreed.
        task.conversations
          .filter((c) => c.kind === "quote" && c.offer && c.supplier === confirmed?.supplier)
          .pop()
      : undefined;
  const repair = task.job === "repair";
  const terms = (offer: Offer) => {
    const plain = offer.price_paise! * task.quantity;
    const full = offer.all_in_total_paise ?? plain;
    const more = full === plain ? "" : `, ${rupees(full)} with everything`;
    const date = day(offer.delivery_date!);
    return repair
      ? `for the whole job${more}, visit on ${date}`
      : `${rupees(plain)} in all${more}, by ${date}`;
  };
  const talks = [...task.conversations].sort((a, b) => a.kind.localeCompare(b.kind));

  return (
    <>
      <header className="state">
        <h2 aria-live="polite">{HEADINGS[task.state] ?? task.state}</h2>
        <p>
          {repair ? `${task.item}, visit` : `${task.quantity} ${task.item}`} by{" "}
          {day(task.needed_by)}
          {task.max_price_paise !== null &&
            `, at most ${rupees(limit)} ${repair ? "in all" : task.unit ? `for each ${task.unit}` : "each"}`}
        </p>
        {lost && <p role="alert">{lost}</p>}
      </header>
      <div className="body">
        {agreed?.offer && (
          <p className="agreed">
            {agreed.supplier}: <strong>{rupees(agreed.offer.price_paise!)}</strong>
            {repair ? " " : " each, "}
            {terms(agreed.offer)}
          </p>
        )}

        {task.report && ["AwaitingDealApproval", "NoGoodOffer"].includes(task.state) && (
          <section className="report">
            <p lang={task.report_language ?? undefined}>{task.report}</p>
            <ReadAloud id={id} busy={busy} run={run} />
          </section>
        )}

        {task.state === "AwaitingDealApproval" && (
          <ul className="offers">
            {best.map((talk, index) => (
              <li key={talk.id} className={index ? "" : "best"}>
                <strong>{rupees(talk.offer!.price_paise!)}</strong>
                <span>
                  {talk.supplier}
                  <small>{terms(talk.offer!)}</small>
                </span>
                {task.real ? (
                  <span className="quiet">To accept, phone them yourself.</span>
                ) : (
                  <button
                    className={index ? "" : "main"}
                    disabled={busy}
                    onClick={() => act(`/offers/${talk.offer!.id}/approve`)}
                  >
                    {repair ? "Book this visit" : "Approve this deal"}
                  </button>
                )}
              </li>
            ))}
          </ul>
        )}
        {task.state === "NoGoodOffer" && closest && (
          <p>
            The closest was {closest.supplier} at {rupees(cost)}
            {cost > limit && `, which is ${rupees(cost - limit)} above your limit`}.
            {!!closest.offer!.missing?.length &&
              ` This supplier ${closest.offer!.missing.join(", and ")}.`}
            {cost > limit && " To accept that price, start a new task with a higher limit."}
          </p>
        )}

        {!["Agreed", "Cancelled"].includes(task.state) &&
          task.follow_ups.map((next) => (
            <p key={next.supplier + next.due_at}>
              {next.state === "waiting"
                ? `Dubash will call ${next.supplier} again on its own: ${clock(next.due_at)}.`
                : `Dubash missed the call to ${next.supplier} planned for ${clock(next.due_at)}. Voice was off or Dubash was not running.`}
            </p>
          ))}

        {task.state === "Agreed" && <OrderCard id={id} label={labelsFor("English")} />}

        {task.shops.length > 0 && task.state !== "Cancelled" && (
          <section className="real">
            <h3>Real {repair ? "people" : "shops"} for this request</h3>
            <p className="quiet">
              {task.real
                ? "Dubash phones one at a time, and only after you approve that call. Check the number on its page first."
                : "Found on the web. The conversations below are practice with AI voices, so their prices are not from these shops."}
            </p>
            <AskShops task={task} label={labelsFor("English")}>
              {(shop) =>
                task.real &&
                canCall &&
                !RUNNING.includes(task.state) && <CallShop shop={shop} busy={busy} act={act} />
              }
            </AskShops>
          </section>
        )}

        <div className="talks">
          {talks.map((talk) => (
            <Talk key={talk.id} talk={talk} limit={limit} />
          ))}
        </div>

        <div className="row">
          {!["Agreed", "Cancelled"].includes(task.state) && (
            <button disabled={busy} onClick={() => act(`/tasks/${id}/cancel`)}>
              Cancel this task
            </button>
          )}
          {!RUNNING.includes(task.state) && <button onClick={leave}>Start a new task</button>}
        </div>
      </div>
    </>
  );
}

function ReadAloud({ id, busy, run }: Pick<Props, "id" | "busy" | "run">) {
  const [sound, setSound] = useState<string>();
  useEffect(() => () => (sound ? URL.revokeObjectURL(sound) : undefined), [sound]);
  if (sound) return <audio controls autoPlay src={sound} />;
  return (
    <button
      disabled={busy}
      onClick={() =>
        run(async () =>
          setSound(URL.createObjectURL(await (await call(`/tasks/${id}/speak`, {})).blob())),
        )
      }
    >
      Read it to me
    </button>
  );
}

/** The digits are typed for each call, so that a wrong click phones nobody. */
function CallShop({
  shop,
  busy,
  act,
}: {
  shop: Shop;
  busy: boolean;
  act: (path: string, body: object) => void;
}) {
  const [digits, setDigits] = useState("");
  return (
    <form
      className="call"
      onSubmit={(event) => {
        event.preventDefault();
        act(`/shops/${shop.id}/call`, { last_four: digits });
      }}
    >
      <label>
        Last four digits, to approve one call
        <input
          inputMode="numeric"
          autoComplete="off"
          maxLength={4}
          value={digits}
          onChange={(event) => setDigits(event.target.value.replace(/\D/g, ""))}
        />
      </label>
      <button disabled={busy || digits !== shop.phone.slice(-4)}>Call this shop</button>
    </form>
  );
}

function Proof({ talk, proof }: { talk: Conversation; proof: NonNullable<Conversation["proof"]> }) {
  const [played, setPlayed] = useState(0);
  const price = rupees(talk.offer!.price_paise!);
  return (
    <div className="proof">
      <button onClick={() => setPlayed(played + 1)}>
        Hear {talk.supplier} say {price}
      </button>
      {played > 0 && (
        <audio
          key={played}
          autoPlay
          controls
          src={`/api/conversations/${talk.id}/recording#t=${proof.from_seconds},${proof.to_seconds}`}
        />
      )}
    </div>
  );
}

function Talk({ talk, limit }: { talk: Conversation; limit: number }) {
  const words = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (talk.state === "live") words.current?.scrollTo(0, words.current.scrollHeight);
  }, [talk.turns.length, talk.state]);

  const waiting = talk.state === "live" && !talk.turns.length;
  const status = waiting
    ? "Waiting to start"
    : talk.state === "live"
      ? "Talking now"
      : talk.outcome
        ? talk.outcome === "no_offer" && talk.offer?.confirmed && talk.offer.price_paise! > limit
          ? "Above your limit"
          : ENDINGS[talk.outcome]
        : "Ended early";
  const rivals = talk.rivals_told;

  return (
    <article className={`talk ${talk.state}`}>
      <header>
        <h3>{talk.supplier}</h3>
        <span className="quiet">{talk.kind === "confirm" ? `Confirming. ${status}` : status}</span>
        {talk.offer?.price_paise != null && (
          <strong>
            {rupees(talk.offer.price_paise)}
            {!talk.offer.confirmed && <small> not repeated back yet</small>}
          </strong>
        )}
      </header>
      {rivals.length > 0 && (
        <p className="rival">
          Told about another supplier's real offer of {rivals.map(rupees).join(", then ")}
        </p>
      )}
      <div
        className="words"
        ref={words}
        tabIndex={0}
        aria-label={`Conversation with ${talk.supplier}`}
      >
        {talk.turns.map((turn, index) => {
          const before = talk.turns[index - 1]?.language;
          return (
            <div key={index}>
              {before && turn.language && before !== turn.language && (
                <p className="switch">Now in {turn.language}</p>
              )}
              <p className={turn.speaker} lang={turn.language === "Hindi" ? "hi" : "en"}>
                <span className="who">
                  {turn.speaker === "dubash" ? "Dubash: " : `${talk.supplier}: `}
                </span>
                {turn.heard_text}
                {!!turn.interrupted && <em> (cut off)</em>}
              </p>
            </div>
          );
        })}
      </div>
      {talk.problem && <p role="alert">{talk.problem}</p>}
      {talk.best_time && <p>Better time to call: {talk.best_time}</p>}
      {talk.wants_person && <p>Wants a person: {talk.wants_person}</p>}
      {talk.proof && <Proof talk={talk} proof={talk.proof} />}
      {talk.has_recording && (
        <audio controls preload="none" src={`/api/conversations/${talk.id}/recording`} />
      )}
    </article>
  );
}
