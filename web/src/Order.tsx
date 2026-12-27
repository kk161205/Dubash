import { useEffect, useState, type ReactNode } from "react";
import { day, read, rupees, type Order, type RealQuote, type Shop, type Task } from "./api";
import type { Labels } from "./labels";
import { TermsRow } from "./Terms";

function Copy({ text, label }: { text: string; label: Labels }) {
  const [said, setSaid] = useState<"copy" | "copied" | "notCopied">("copy");
  return (
    <button
      onClick={() =>
        navigator.clipboard.writeText(text).then(
          () => setSaid("copied"),
          () => setSaid("notCopied"),
        )
      }
    >
      <span role="status">{label[said]}</span>
    </button>
  );
}

/** The order after the last yes. It shows nothing for a job that ended without a deal. */
export function OrderCard({ id, label }: { id: string; label: Labels }) {
  const [order, setOrder] = useState<Order>();
  useEffect(() => {
    let stopped = false;
    read<Order>(`/tasks/${id}/order`)
      .then((next) => !stopped && setOrder(next))
      .catch(() => undefined);
    return () => {
      stopped = true;
    };
  }, [id]);
  if (!order?.agreed) return null;
  return (
    <section className="order">
      <header>
        <h3>{order.title}</h3>
        <Copy text={order.text} label={label} />
      </header>
      <dl>
        {order.lines.map((line) => (
          <div key={line.name}>
            <dt>{line.name}</dt>
            <dd>{line.value}</dd>
          </div>
        ))}
      </dl>
      {order.practice && <small>{label.practice}</small>}
    </section>
  );
}

/** A message that the person may send, with everything needed to send it. */
function Letter({ title, text, whatsapp, label }: LetterProps) {
  return (
    <div className="letter">
      {title && <strong>{title}</strong>}
      <p lang="en">{text}</p>
      <div className="row">
        <Copy text={text} label={label} />
        {whatsapp && (
          <a href={whatsapp} target="_blank" rel="noreferrer noopener">
            {label.open}
          </a>
        )}
      </div>
    </div>
  );
}
type LetterProps = { title?: string; text: string; whatsapp?: string | null; label: Labels };

type ReplyProps = { shop: Shop; label: Labels; done: (quotes: RealQuote[]) => void };

/** The person adds what a real shop answered, as words or as a photo. */
function AddReply({ shop, label, done }: ReplyProps) {
  const [open, setOpen] = useState(false);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");
  const add = async (path: string, body: unknown) => {
    setBusy(true);
    setProblem("");
    try {
      done(await read<RealQuote[]>(`/shops/${shop.id}/${path}`, body));
      setText("");
      setOpen(false);
    } catch (error) {
      setProblem((error as Error).message);
    }
    setBusy(false);
  };
  if (!open)
    return (
      <button className="reply" onClick={() => setOpen(true)}>
        {label.paste}
      </button>
    );
  return (
    <form
      className="reply"
      onSubmit={(event) => {
        event.preventDefault();
        add("reply", { text });
      }}
    >
      <textarea
        autoFocus
        rows={3}
        maxLength={2000}
        aria-label={`${label.pasteHere}, ${shop.name}`}
        placeholder={label.pasteHere}
        value={text}
        disabled={busy}
        onChange={(event) => setText(event.target.value)}
      />
      {problem && <p role="alert">{problem}</p>}
      <div className="row">
        <button className="main" disabled={busy || text.trim().length < 2}>
          {busy ? label.adding : label.add}
        </button>
        <label className="file" aria-disabled={busy}>
          {label.photo}
          <input
            type="file"
            accept=".jpg,.jpeg,.png,.pdf"
            disabled={busy}
            onChange={(event) => {
              const file = event.target.files?.[0];
              event.target.value = "";
              if (!file) return;
              const form = new FormData();
              form.append("file", file);
              add("reply-photo", form);
            }}
          />
        </label>
      </div>
    </form>
  );
}

function Quote({ quote, repair, label }: { quote: RealQuote; repair: boolean; label: Labels }) {
  return (
    <article>
      <header>
        <strong>{quote.shop}</strong>
        <strong>{quote.price_paise ? rupees(quote.price_paise) : label.unsaid}</strong>
      </header>
      {quote.delivery_date && (
        <small>
          {repair ? label.visit : label.delivery}: {day(quote.delivery_date)}
        </small>
      )}
      <TermsRow offer={quote} repair={repair} unfit={label.but} label={label} />
      {quote.next_message && (
        <Letter
          title={label.askNext}
          text={quote.next_message}
          whatsapp={quote.next_whatsapp}
          label={label}
        />
      )}
      {quote.go_ahead && (
        <details>
          <summary>{label.goAhead}</summary>
          <Letter text={quote.go_ahead} whatsapp={quote.go_ahead_whatsapp} label={label} />
        </details>
      )}
    </article>
  );
}

type AskProps = { task: Task; label: Labels; children?: (shop: Shop) => ReactNode };

/** The real shops, and a message that the person can send them. Dubash sends nothing. */
export function AskShops({ task, label, children }: AskProps) {
  // Newer than the task, which is not read again after the job is over.
  const [added, setAdded] = useState<RealQuote[]>();
  const quotes = added ?? task.real_quotes;
  return (
    <div className="shops">
      <p>{label.askNote}</p>
      <Letter text={task.enquiry} label={label} />
      <ul className="found">
        {task.shops.map((shop) => (
          <li key={shop.id}>
            <strong>{shop.name}</strong>
            <span>{shop.area}</span>
            <a href={`tel:${shop.phone}`}>{shop.phone}</a>
            {shop.through && (
              <span>
                {shop.through === "a forwarding service"
                  ? label.forwarded
                  : label.through.replace("#", shop.through)}
              </span>
            )}
            {shop.whatsapp && (
              <a href={shop.whatsapp} target="_blank" rel="noreferrer noopener">
                {label.open}
              </a>
            )}
            <a href={shop.source} target="_blank" rel="noreferrer noopener">
              {label.page}
            </a>
            <AddReply shop={shop} label={label} done={setAdded} />
            {children?.(shop)}
          </li>
        ))}
      </ul>
      {quotes.length > 0 && (
        <section className="quotes">
          <h3>{label.quotes}</h3>
          <small>{label.quotesNote}</small>
          {quotes.map((quote) => (
            <Quote key={quote.shop_id} quote={quote} repair={task.job === "repair"} label={label} />
          ))}
        </section>
      )}
    </div>
  );
}
