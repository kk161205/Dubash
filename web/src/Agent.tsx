import { useEffect, useRef, useState } from "react";
import { read } from "./api";
import { EXAMPLES } from "./examples";
import { LiveJob, OfferCard } from "./Job";
import { OrderCard } from "./Order";
import { labelsFor } from "./labels";
import { Icon, Mark, type Mood } from "./Mark";
import { useDubash, type Memory, type Now } from "./useDubash";

type Props = {
  /** The small window of the Windows app. On the website it fills the page. */
  app?: boolean;
  publicDemo?: boolean;
  home?: () => void;
  open?: (task: string) => void;
};

/** One conversation with Dubash. Prices, offers and answers appear inside it. */
export function Agent({ app = false, publicDemo, home, open }: Props) {
  const [settings, setSettings] = useState(false);
  const dubash = useDubash(app, settings);
  const { now, mood, sent, problem, typed, setTyped, meter, player, start, answer } = dubash;
  const label = labelsFor(now?.about.language);
  const chat = now?.chat ?? [];
  const last = chat.at(-1);
  const pending = sent && !(last?.who === "you" && last.text === sent);
  const thinking = mood === "thinking";
  const listening = mood === "listening" || mood === "asking";
  const working = now?.state === "working" || now?.state === "confirming";
  const face: Mood = listening
    ? "listen"
    : thinking || working
      ? "work"
      : now?.state === "done"
        ? "done"
        : "rest";
  const empty = !!now && !chat.length && !sent && !thinking;

  // New words stay in sight, unless the person has scrolled up to read.
  const page = useRef<HTMLDivElement>(null);
  const column = useRef<HTMLDivElement>(null);
  const follow = useRef(true);
  useEffect(() => {
    const box = page.current!;
    const grown = new ResizeObserver(() => follow.current && box.scrollTo(0, box.scrollHeight));
    grown.observe(column.current!);
    grown.observe(box);
    return () => grown.disconnect();
  }, []);
  useEffect(() => {
    if (sent) follow.current = true;
  }, [sent]);

  const box = useRef<HTMLTextAreaElement>(null);
  useEffect(() => {
    const field = box.current!;
    field.style.height = "auto";
    field.style.height = `${Math.min(field.scrollHeight, 160)}px`;
  }, [typed]);
  const submit = () => {
    const text = typed.trim();
    if (!text || thinking) return;
    setTyped("");
    answer(text);
  };
  const more = (task: string) =>
    window.pywebview ? window.pywebview.api.details(task) : open?.(task);
  // The first line of Dubash with a new job is where that job began.
  const begins = new Set<number>();
  const seen = new Set<string>();
  chat.forEach((line, index) => {
    if (line.who !== "dubash" || !line.task || seen.has(line.task)) return;
    seen.add(line.task);
    begins.add(index);
  });
  // The order belongs under the last words about a job, once that job is over.
  const ends = new Set(
    [...seen]
      .filter((task) => task !== now!.task || now!.state === "done")
      .map((task) => chat.findLastIndex((line) => line.who === "dubash" && line.task === task)),
  );
  const bestOf = (task: string | null) =>
    chat.findLast((line) => line.offer && line.task === task)?.offer?.supplier;

  return (
    <section className={app ? "agent app" : "agent"} ref={meter}>
      <header className="pywebview-drag-region">
        {home ? (
          <button className="brand" onClick={home} aria-label="Dubash, first page">
            <Mark mood={face} /> Dubash
          </button>
        ) : (
          <strong className="brand">
            <Mark mood={face} /> Dubash
          </strong>
        )}
        <button className="bare" onClick={() => setSettings(true)}>
          About you
        </button>
        {!!chat.length && (
          <button className={app ? "bare" : ""} onClick={dubash.startOver} disabled={thinking}>
            <span>
              New <span className="wide">conversation</span>
            </span>
          </button>
        )}
        {window.pywebview && (
          <button className="bare" onClick={() => window.pywebview!.api.rest()}>
            Hide
          </button>
        )}
      </header>

      <div
        className="chat"
        ref={page}
        onScroll={({ currentTarget: at }) =>
          (follow.current = at.scrollHeight - at.scrollTop - at.clientHeight < 80)
        }
      >
        <div className="column" ref={column} data-empty={empty}>
          {empty && (
            <Welcome
              app={app}
              now={now}
              listening={listening}
              answer={answer}
              bill={(file) => dubash.useBill(file, label)}
            />
          )}
          {chat.map((line, index) =>
            line.who === "you" ? (
              <p key={index} className="mine" lang={line.language}>
                {line.text}
              </p>
            ) : (
              <div key={index} className="hers">
                <Mark
                  mood={line !== last ? "rest" : face === "done" || face === "work" ? face : "rest"}
                />
                <div>
                  <p lang={line.language}>{line.text}</p>
                  {begins.has(index) && (
                    <LiveJob
                      id={line.task!}
                      active={line.task === now!.task && now!.state !== "done"}
                      search={
                        line.task === now!.task
                          ? now!.steps.find((step) => step.who === "shops")?.state
                          : undefined
                      }
                      working={line.task === now!.task && now!.state === "working"}
                      best={bestOf(line.task)}
                      label={label}
                      more={() => more(line.task!)}
                    />
                  )}
                  {line.offer && (
                    <OfferCard
                      deal={line.offer}
                      label={label}
                      answer={
                        line === chat.findLast((one) => one.offer) &&
                        now!.state === "deciding" &&
                        !thinking
                          ? (yes) => answer(yes ? label.yes : label.no)
                          : undefined
                      }
                    />
                  )}
                  {ends.has(index) && <OrderCard id={line.task!} label={label} />}
                  {line === last && mood === "quiet" && now!.say.text === line.text && (
                    <button
                      className="bare hear"
                      onClick={() => dubash.speak(now!.say.number, false)}
                    >
                      <Icon name="sound" /> Listen
                    </button>
                  )}
                </div>
              </div>
            ),
          )}
          {pending && <p className="mine">{sent}</p>}
          {thinking && (
            <div className="hers">
              <Mark mood="work" />
              <p className="quiet">{label.thinking}</p>
            </div>
          )}
        </div>
      </div>

      <form
        className="composer"
        onSubmit={(event) => {
          event.preventDefault();
          submit();
        }}
      >
        <div className="column">
          {problem && <p role="alert">{problem}</p>}
          <div className="box">
            <BillButton
              name="Use a photo of an old bill"
              use={(file) => dubash.useBill(file, label)}
              disabled={thinking}
            />
            <textarea
              ref={box}
              rows={1}
              maxLength={2000}
              aria-label="Message Dubash"
              placeholder={
                mood === "asking"
                  ? label.asking
                  : mood === "listening"
                    ? label.listening
                    : "Speak or type"
              }
              value={typed}
              onChange={(event) => setTyped(event.target.value)}
              onKeyDown={(event) => {
                if (event.key !== "Enter" || event.shiftKey || event.nativeEvent.isComposing)
                  return;
                event.preventDefault();
                submit();
              }}
            />
            {typed.trim() ? (
              <button className="main square" aria-label="Send" disabled={thinking}>
                <Icon name="send" />
              </button>
            ) : (
              <button
                type="button"
                className={listening ? "main square recording" : "main square"}
                onClick={start}
                disabled={thinking}
                aria-label={listening ? "Stop listening" : "Speak to Dubash"}
              >
                <Icon name="microphone" />
              </button>
            )}
          </div>
          {!app && (
            <small>
              AIs play the suppliers here. Nobody is phoned and nothing is ordered.
              {publicDemo && " Leave out private details, such as phone numbers."}
            </small>
          )}
        </div>
      </form>

      {settings && (
        <About
          memory={now?.memory ?? { likes: [], jobs: [] }}
          app={app}
          forget={dubash.forget}
          close={() => setSettings(false)}
        />
      )}
      <audio ref={player} hidden />
    </section>
  );
}

function BillButton({
  name,
  use,
  disabled,
}: {
  name: string;
  use: (file: File) => void;
  disabled: boolean;
}) {
  return (
    <label className="file square bare" title={name} aria-disabled={disabled}>
      <Icon name="photo" />
      <input
        type="file"
        aria-label={name}
        accept=".jpg,.jpeg,.png,.pdf"
        disabled={disabled}
        onChange={(event) => {
          const file = event.target.files?.[0];
          event.target.value = "";
          if (file) use(file);
        }}
      />
    </label>
  );
}

function Welcome({
  app,
  now,
  listening,
  answer,
  bill,
}: {
  app: boolean;
  now: Now;
  listening: boolean;
  answer: (text: string) => void;
  bill: (file: File) => void;
}) {
  const label = labelsFor(now.about.language);
  const { name, jobs } = now.memory;
  const known = name || jobs.length;
  const hello = known ? label.back.replace("#", name ? `, ${name}` : "") : label.hello;
  if (app)
    return (
      <div className="hello">
        <Mark mood={listening ? "listen" : "rest"} />
        <h1>{listening ? label.listening : hello}</h1>
        <p className="quiet">
          Press <kbd>Ctrl</kbd> <kbd>Alt</kbd> <kbd>D</kbd> anywhere, and speak.
        </p>
      </div>
    );
  const ideas = EXAMPLES.slice(0, jobs.length ? 2 : 3);
  return (
    <div className="hello">
      <h1>{hello}</h1>
      <ul>
        {!!jobs.length && (
          <li>
            <button onClick={() => answer(label.sameAgain)}>
              <span>
                {label.again}: {jobs.at(-1)!.item}
              </span>
              <Icon name="next" />
            </button>
          </li>
        )}
        {ideas.map((idea) => (
          <li key={idea.name}>
            <button onClick={() => answer(idea.words)}>
              <span>{idea.words}</span>
              <Icon name="next" />
            </button>
          </li>
        ))}
        <li>
          <button
            onClick={async () => {
              const reply = await fetch("/example-bill.png");
              bill(new File([await reply.blob()], "example-bill.png"));
            }}
          >
            <span>{label.bill}</span>
            <Icon name="next" />
          </button>
        </li>
      </ul>
    </div>
  );
}

type AboutProps = {
  memory: Memory;
  app: boolean;
  forget: () => Promise<void>;
  close: () => void;
};

function About({ memory, app, forget, close }: AboutProps) {
  const [name, setName] = useState(memory.name ?? "");
  const [place, setPlace] = useState(memory.place ?? "");
  const [problem, setProblem] = useState("");
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const shown = dialog.current!;
    shown.showModal();
    return () => shown.close();
  }, []);
  const run = (work: Promise<unknown>) =>
    work.then(close).catch((error: Error) => setProblem(error.message));
  return (
    <dialog
      ref={dialog}
      onCancel={close}
      onClick={(event) => event.target === dialog.current && close()}
    >
      <form
        onSubmit={(event) => {
          event.preventDefault();
          run(read("/assistant/about", { name, place }));
        }}
      >
        <h2>What I remember</h2>
        <label>
          Your name
          <input value={name} maxLength={80} onChange={(event) => setName(event.target.value)} />
        </label>
        <label>
          Your area and town
          <input
            value={place}
            maxLength={80}
            placeholder="Indiranagar, Bengaluru"
            onChange={(event) => setPlace(event.target.value)}
          />
        </label>
        {!!memory.likes.length && <p>You told me: {memory.likes.join("; ")}.</p>}
        {!!memory.jobs.length && (
          <p>
            Earlier jobs:{" "}
            {memory.jobs
              .map((job) => `${job.quantity} x ${job.item}${job.best && ` at ₹${job.best}`}`)
              .join("; ")}
            .
          </p>
        )}
        <p className="quiet">
          Suppliers hear your name. Your highest price stays secret.{" "}
          {app
            ? "This memory stays on this computer."
            : "This memory stays in this browser. The website deletes its own copy after about two hours without use."}
        </p>
        {problem && <p role="alert">{problem}</p>}
        <div className="row">
          <button className="main">Keep this</button>
          <button type="button" onClick={() => run(forget())}>
            Forget everything
          </button>
        </div>
      </form>
    </dialog>
  );
}
