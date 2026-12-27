import { useEffect, useState, type ReactNode } from "react";
import { day, read, rupees, type Conversation, type Task } from "./api";
import type { Labels } from "./labels";
import type { Deal } from "./useDubash";

export type Row = { name: string; state: string; prices: number[]; words?: ReactNode };

type Stage = "done" | "now" | "next";
/** Plan, search, bargain, compare, decide and confirm. Some of them run side by side. */
export type Stages = [Stage, Stage, Stage, Stage, Stage, Stage];
const SAID: Record<Stage, string> = { done: "done", now: "now", next: "not yet" };

type CardProps = {
  title: string;
  stages: Stages;
  shops: string;
  rows: Row[];
  limit: number;
  best?: string;
  label: Labels;
  more?: () => void;
};

/** One job in the conversation: each supplier, and how far its price came down. */
export function JobCard({ title, stages, shops, rows, limit, best, label, more }: CardProps) {
  const known = [limit, ...rows.flatMap((row) => row.prices)];
  const low = Math.min(...known);
  const high = Math.max(...known);
  const room = (high - low) * 0.12 || limit * 0.1;
  const at = (price: number) => `${((price - low + room) / (high - low + 2 * room)) * 100}%`;
  return (
    <section className="job">
      <header>
        <h3>{title}</h3>
        <small role="status">{shops}</small>
      </header>
      <ol className="stages">
        {label.stages.split("|").map((name, index) => (
          <li key={name} data-stage={stages[index]}>
            {name}
            <span className="who">: {SAID[stages[index]]}</span>
          </li>
        ))}
      </ol>
      {rows.map(({ name, state, prices, words }) => {
        const first = prices[0];
        const last = prices.at(-1);
        const line = (
          <>
            <span className="name">
              {name}
              <small>AI, {label[state as keyof Labels] ?? state}</small>
            </span>
            <span className="track" aria-hidden="true">
              <u style={{ left: at(limit) }} />
              {last !== undefined && (
                <>
                  <b
                    style={{
                      left: at(Math.min(first, last)),
                      right: `calc(100% - ${at(Math.max(first, last))})`,
                    }}
                  />
                  <i className="first" style={{ left: at(first) }} />
                  <i style={{ left: at(last) }} />
                </>
              )}
            </span>
            <strong>{last !== undefined && rupees(last)}</strong>
          </>
        );
        const look = name === best ? "best" : state === "no_offer" ? "out" : "";
        return words ? (
          <details key={name} className={look}>
            <summary>{line}</summary>
            {words}
          </details>
        ) : (
          <div key={name} className={`line ${look}`}>
            {line}
          </div>
        );
      })}
      {more && (
        <button className="bare" onClick={more}>
          See everything about this job
        </button>
      )}
    </section>
  );
}

type OfferProps = { deal: Deal; label: Labels; answer?: (yes: boolean) => void };

export function OfferCard({ deal, label, answer }: OfferProps) {
  const repair = deal.job === "repair";
  return (
    <section className="offer">
      <h3>{deal.supplier}</h3>
      <dl>
        <div>
          <dt>{repair ? label.whole : label.each}</dt>
          <dd>{rupees(deal.price_paise)}</dd>
        </div>
        {!repair && (
          <div>
            <dt>{label.all.replace("#", deal.quantity.toLocaleString("en-IN"))}</dt>
            <dd>{rupees(deal.total_paise)}</dd>
          </div>
        )}
        <div>
          <dt>{repair ? label.visit : label.delivery}</dt>
          <dd>{day(deal.delivery_date)}</dd>
        </div>
      </dl>
      {answer && (
        <div className="row">
          <button className="main" onClick={() => answer(true)}>
            {label.yes}
          </button>
          <button onClick={() => answer(false)}>{label.no}</button>
        </div>
      )}
    </section>
  );
}

function stagesOf(task: Task, looking: boolean, working: boolean): Stages {
  // A busy supplier is called back before the result, so the bargaining is not over yet.
  const back = working && task.follow_ups.some((call) => call.state === "waiting");
  const talking = task.state === "Talking" || back;
  const agreed = task.state === "Agreed";
  const said = agreed || task.state === "Confirming";
  const compared = said || (!talking && !working && !!task.report);
  return [
    "done",
    looking ? "now" : "done",
    talking ? "now" : "done",
    compared ? "done" : talking ? "next" : "now",
    said ? "done" : compared && task.state !== "Cancelled" ? "now" : "next",
    agreed ? "done" : said ? "now" : "next",
  ];
}

type LiveProps = {
  id: string;
  /** This job is still going on, so it changes every second. */
  active: boolean;
  looking: boolean;
  /** The result has not been told yet. */
  working: boolean;
  best?: string;
  label: Labels;
  more: () => void;
};

/** The same card for a real job on the server. */
export function LiveJob({ id, active, looking, working, best, label, more }: LiveProps) {
  const [task, setTask] = useState<Task>();
  useEffect(() => {
    let stopped = false;
    let timer = 0;
    const look = () =>
      read<Task>(`/tasks/${id}`)
        .then((next) => !stopped && setTask(next))
        // The website forgets old jobs. The words of the conversation are still there.
        .catch(() => undefined)
        .finally(() => {
          if (active && !stopped) timer = window.setTimeout(look, 1000);
        });
    look();
    return () => {
      stopped = true;
      window.clearTimeout(timer);
    };
  }, [id, active]);

  if (!task?.max_price_paise) return null;
  const repair = task.job === "repair";
  // A busy supplier is called twice, and the newest call counts.
  const talks = new Map<string, Conversation[]>();
  for (const talk of task.conversations)
    if (talk.kind === "quote")
      talks.set(talk.supplier, [...(talks.get(talk.supplier) ?? []), talk]);
  const found = task.shops.length;
  return (
    <JobCard
      title={`${repair ? "" : `${task.quantity} `}${task.item}, ${(repair
        ? label.mostInAll
        : label.most
      ).replace("#", rupees(task.max_price_paise))}`}
      stages={stagesOf(task, looking, working)}
      shops={
        looking
          ? label.looking
          : found === 0
            ? label.none
            : found === 1
              ? label.one
              : label.many.replace("#", String(found))
      }
      rows={[...talks].map(([name, calls]) => {
        const last = calls.at(-1)!;
        const turns = calls.flatMap((one) => one.turns);
        return {
          name,
          state:
            last.state === "live"
              ? last.turns.length
                ? "live"
                : "waiting"
              : (last.outcome ?? "ended"),
          prices: last.prices,
          words: turns.length > 0 && (
            <div className="said">
              {turns.map((turn, index) => (
                <p key={index} lang={turn.language === "Hindi" ? "hi" : "en"}>
                  <b>{turn.speaker === "dubash" ? "Dubash" : "Supplier"}</b>
                  <span>{turn.heard_text}</span>
                </p>
              ))}
            </div>
          ),
        };
      })}
      limit={task.max_price_paise}
      best={best}
      label={label}
      more={active && !talks.size ? undefined : more}
    />
  );
}
