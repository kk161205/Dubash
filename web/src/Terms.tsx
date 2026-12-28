import { rupees, type Terms } from "./api";
import type { Labels } from "./labels";

type Props = {
  /** An AI's offer, or the quote of a real shop. */
  offer: { terms?: Terms; all_in_paise?: number | null; missing?: string[]; condition?: string };
  repair: boolean;
  /** Stands before the needs that it does not meet. */
  unfit: string;
  label: Labels;
};

/** What an offer includes. A supplier who did not say something has not said no. */
export function TermsRow({ offer, repair, unfit, label }: Props) {
  const terms = offer.terms!;
  const percent = (share: number) => `${label.extra}, ${share}%`;
  const gst =
    terms.gst === "included"
      ? label.included
      : terms.gst === "extra"
        ? terms.gst_percent
          ? percent(terms.gst_percent)
          : label.usual
        : terms.gst === "none"
          ? label.noneGiven
          : label.unsaid;
  const delivery =
    terms.delivery === "included"
      ? label.included
      : terms.delivery === "none"
        ? label.notOffered
        : terms.delivery === "extra"
          ? terms.delivery_paise
            ? `${label.extra}, ${rupees(terms.delivery_paise)}`
            : terms.delivery_percent
              ? percent(terms.delivery_percent)
              : label.extra
          : label.unsaid;
  const warranty =
    terms.warranty_months === null
      ? label.unsaid
      : terms.warranty_months
        ? (terms.warranty_months === 1 ? label.months.replace(/s$/, "") : label.months).replace(
            "#",
            String(terms.warranty_months),
          )
        : label.noneGiven;
  const bill = terms.bill === null ? label.unsaid : terms.bill ? label.haveIt : label.noneGiven;
  // Something that nobody named may still be added to the price.
  const open =
    !terms.gst ||
    (!repair &&
      (!terms.delivery ||
        (terms.delivery === "extra" && !terms.delivery_paise && !terms.delivery_percent)));
  const known = offer.all_in_paise ? rupees(offer.all_in_paise) : "";
  const cost = known && open ? label.orMore.replace("#", known) : known || label.unsaid;
  const cells = [
    [repair ? label.fullWhole : label.full, cost],
    [label.gst, gst],
    ...(repair ? [] : [[label.delivery, delivery]]),
    [label.warranty, warranty],
    [label.billPaper, bill],
    ...(terms.brand ? [[label.brand, terms.brand]] : []),
  ];
  return (
    <div className="terms">
      <dl>
        {cells.map(([name, value]) => (
          <div key={name} data-unsaid={value === label.unsaid}>
            <dt>{name}</dt>
            <dd>{value}</dd>
          </div>
        ))}
      </dl>
      {!!offer.condition && <p>{offer.condition}</p>}
      {!!offer.missing?.length && (
        <p>
          {unfit}: {offer.missing.join(", ")}
        </p>
      )}
    </div>
  );
}
