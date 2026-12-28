import { useEffect, useState, type ReactNode } from "react";
import { day, read, rupees, type Conversation, type Task } from "./api";
import { labelsFor, type Labels } from "./labels";
import { AskShops } from "./Order";
import { TermsRow } from "./Terms";
import type { Deal } from "./useDubash";

export type Row = {
  name: string;
  state: string;
  prices: number[];
  words?: ReactNode;
  terms?: ReactNode;
};

type Stage = "done" | "now" | "next";
/** Plan, search, bargain, compare, decide and confirm. Some of them run side by side. */
export type Stages = [Stage, Stage, Stage, Stage, Stage, Stage];
const SAID: Record<Stage, string> = { done: "done", now: "now", next: "not yet" };

type CardProps = {
  title: string;
  stages: Stages;
  shops: string;
  needs?: string;
  rows: Row[];
  /** Null if the person named no highest price. */
  limit: number | null;
  best?: string;
  label: Labels;
  /** What else the person can do, under the suppliers. */
  children?: ReactNode;
  more?: () => void;
};

/** One job in the conversation: each supplier, and how far its price came down. */
export function JobCard(card: CardProps) {
  const { title, stages, shops, needs, rows, limit, best, label, children, more } = card;
  const known = [...(limit === null ? [] : [limit]), ...rows.flatMap((row) => row.prices)];
  const low = Math.min(...known);
  const high = Math.max(...known);
  const room = (high - low) * 0.12 || low * 0.1;
  const at = (price: number) => `${((price - low + room) / (high - low + 2 * room)) * 100}%`;
  return (
    <section className="job">
      <header>
        <h3>{title}</h3>
        <small role="status">{shops}</small>
        {needs && <small className="needs">{needs}</small>}
      </header>
      <ol className="stages">
        {label.stages.split("|").map((name, index) => (
          <li key={name} data-stage={stages[index]}>
            {name}
            <span className="who">: {SAID[stages[index]]}</span>
          </li>
        ))}
      </ol>
      {rows.map(({ name, state, prices, words, terms }) => {
        const first = prices[0];
        const last = prices.at(-1);
        const line = (
          <>
            <span className="name">
              {name}
              <small>AI, {label[state as keyof Labels] ?? state}</small>
            </span>
            <span className="track" aria-hidden="true">
              {limit !== null && <u style={{ left: at(limit) }} />}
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
        return (
          <div key={name} className={look}>
            {words ? (
              <details>
                <summary>{line}</summary>
                {words}
              </details>
            ) : (
              <div className="line">{line}</div>
            )}
            {terms}
          </div>
        );
      })}
      {children}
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
          <dt>{repair ? label.whole : (deal.one ?? label.each)}</dt>
          <dd>{rupees(deal.price_paise)}</dd>
        </div>
        {!repair && (
          <div>
            <dt>{deal.all ?? label.all.replace("#", deal.quantity.toLocaleString("en-IN"))}</dt>
            <dd>{rupees(deal.total_paise)}</dd>
          </div>
        )}
        {!!deal.all_in_total_paise && deal.all_in_total_paise !== deal.total_paise && (
          <div>
            <dt>{label.withAll}</dt>
            <dd>{rupees(deal.all_in_total_paise)}</dd>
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

function stagesOf(task: Task, search: string | undefined, working: boolean): Stages {
  // A busy supplier is called back before the result, so the bargaining is not over yet.
  const back = working && task.follow_ups.some((call) => call.state === "waiting");
  const talking = task.state === "Talking" || back;
  const agreed = task.state === "Agreed";
  const said = agreed || task.state === "Confirming";
  const compared = said || (!talking && !working && !!task.report);
  return [
    "done",
    search === "live" ? "now" : search === "failed" || search === "later" ? "next" : "done",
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
  /** "live", "failed", "later" or how many real shops were found. An old job has none. */
  search?: string;
  /** The result has not been told yet. */
  working: boolean;
  best?: string;
  label: Labels;
  more: () => void;
};

/** The same card for a real job on the server. */
export function LiveJob({ id, active, search, working, best, label, more }: LiveProps) {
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

  if (!task) return null;
  const looking = search === "live";
  const repair = task.job === "repair";
  // A busy supplier is called twice, and the newest call counts.
  const talks = new Map<string, Conversation[]>();
  for (const talk of task.conversations)
    if (talk.kind === "quote")
      talks.set(talk.supplier, [...(talks.get(talk.supplier) ?? []), talk]);
  const found = task.shops.length;
  const most =
    task.max_price_paise !== null &&
    (repair ? label.mostInAll : task.unit ? label.mostUnit : label.most)
      .replace("#", rupees(task.max_price_paise))
      .replace("@", task.unit ?? "");
  // Until the best one is known, they stay in the order in which they were asked.
  const place = (row: { name: string; cost: number }) => (row.name === best ? -1 : row.cost);
  return (
    <JobCard
      title={`${repair ? "" : `${task.quantity} `}${task.item}${most ? `, ${most}` : ""}`}
      // The server names them in English.
      needs={
        task.must_have.length && label.needs === labelsFor("English").needs
          ? `${label.needs}: ${task.must_have.join(", ")}`
          : undefined
      }
      stages={stagesOf(task, search, working)}
      shops={
        looking
          ? label.looking
          : found === 0
            ? search === "failed"
              ? label.searchFailed
              : search === "later"
                ? label.searchLater
                : search === "0"
                  ? label.none
                  : ""
            : found === 1
              ? label.one
              : label.many.replace("#", String(found))
      }
      rows={[...talks]
        .map(([name, calls]) => {
          const last = calls.at(-1)!;
          const offer = last.outcome === "offer" ? last.offer : null;
          const turns = calls.flatMap((one) => one.turns);
          return {
            name,
            cost: offer?.all_in_paise ?? Infinity,
            terms: offer?.terms && (
              <TermsRow offer={offer} repair={repair} unfit={label.unfit} label={label} />
            ),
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
        })
        .sort((one, two) => (best ? place(one) - place(two) || 0 : 0))}
      limit={task.max_price_paise}
      best={best}
      label={label}
      more={active && !talks.size ? undefined : more}
    >
      {!looking && found > 0 && (
        <details className="own">
          <summary>
            {found === 1 ? label.askOne : label.askMany.replace("#", String(found))}
          </summary>
          <AskShops task={task} label={label} />
        </details>
      )}
    </JobCard>
  );
}
