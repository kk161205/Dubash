import { useEffect, useState, type ReactNode } from "react";
import { read, type Order, type Shop, type Task } from "./api";
import type { Labels } from "./labels";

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

type AskProps = { task: Task; label: Labels; children?: (shop: Shop) => ReactNode };

/** The real shops, and a message that the person can send them. Dubash sends nothing. */
export function AskShops({ task, label, children }: AskProps) {
  return (
    <div className="shops">
      <p>{label.askNote}</p>
      <div className="letter">
        <p lang="en">{task.enquiry}</p>
        <Copy text={task.enquiry} label={label} />
      </div>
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
            {children?.(shop)}
          </li>
        ))}
      </ul>
    </div>
  );
}
