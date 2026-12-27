import { rupees, type Offer } from "./api";
import type { Labels } from "./labels";

/** What an offer includes. A supplier who did not say something has not said no. */
export function TermsRow({
  offer,
  repair,
  label,
}: {
  offer: Offer;
  repair: boolean;
  label: Labels;
}) {
  const terms = offer.terms!;
  const percent = (share: number) => `${label.extra}, ${share}%`;
  const gst =
    terms.gst === "included"
      ? label.included
      : terms.gst === "extra"
        ? terms.gst_percent
          ? percent(terms.gst_percent)
          : label.usual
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
        ? label.months.replace("#", String(terms.warranty_months))
        : label.noneGiven;
  const bill = terms.bill === null ? label.unsaid : terms.bill ? label.haveIt : label.noneGiven;
  // Something that nobody named may still be added to the price.
  const open =
    !terms.gst ||
    (!repair &&
      (!terms.delivery ||
        (terms.delivery === "extra" && !terms.delivery_paise && !terms.delivery_percent)));
  const cost = rupees(offer.all_in_paise!);
  const cells = [
    [repair ? label.fullWhole : label.full, open ? label.orMore.replace("#", cost) : cost],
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
      {!!offer.missing?.length && (
        <p>
          {label.unfit}: {offer.missing.join(", ")}
        </p>
      )}
    </div>
  );
}
