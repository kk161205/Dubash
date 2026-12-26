import { useEffect, useRef, useState } from "react";
import { Stall } from "./Stall";
import {
  read,
  USER_LANGUAGES,
  type Found,
  type Job,
  type Language,
  type Plan,
  type Supplier,
} from "./api";

const MAX_SECONDS = 29;
const MAX_SUPPLIERS = 4;
const people = (...names: string[]): Supplier[] =>
  names.map((name) => ({ name, language: "Hindi" }));
const PRACTICE: Record<Job, Supplier[]> = {
  buy: people("Sharma Store", "City Traders", "Gupta Traders", "Verma Stores"),
  repair: people("Raju Repairs", "HomeFix", "Khan Services", "Verma Works"),
};

const EXAMPLES = [
  {
    name: "50 कुर्सियाँ",
    words: "मुझे एक हफ़्ते में 50 प्लास्टिक की कुर्सियाँ चाहिए, एक के 700 रुपये से ज़्यादा नहीं।",
  },
  {
    name: "Fan repair",
    words:
      "My ceiling fan makes a loud noise and turns slowly. Find someone to repair it within 3 days, for at most 700 rupees.",
  },
  {
    name: "नल की मरम्मत",
    words: "रसोई का नल टपक रहा है। दो दिन में कोई ठीक कर दे, 500 रुपये से ज़्यादा नहीं।",
  },
  {
    name: "50 நாற்காலிகள்",
    words:
      "எனக்கு ஒரு வாரத்திற்குள் 50 பிளாஸ்டிக் நாற்காலிகள் வேண்டும். ஒன்றுக்கு 700 ரூபாய்க்கு மேல் வேண்டாம்.",
  },
  {
    name: "Office chairs",
    words: "I need 12 office chairs within a week, at most 3500 rupees for each one.",
  },
];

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

/** "real" only makes the list of shops. Each call is approved later, by itself. */
type How = "text" | "voice" | "real";

type Props = {
  publicDemo: boolean;
  canSearch: boolean;
  canSpeak: boolean;
  canCall: boolean;
  busy: boolean;
  run: (work: () => Promise<void>) => void;
  open: (id: string) => void;
};

export function Request({ publicDemo, canSearch, canSpeak, canCall, busy, run, open }: Props) {
  const [words, setWords] = useState("");
  const [plan, setPlan] = useState<Plan>();
  const [suppliers, setSuppliers] = useState<Supplier[]>(PRACTICE.buy);
  const [note, setNote] = useState("");
  const [paper, setPaper] = useState("");

  const show = (next: Plan, from = "") => {
    // Keep the names that the user typed or read from a file.
    if (Object.values(PRACTICE).includes(suppliers)) setSuppliers(PRACTICE[next.job]);
    setPaper(from);
    setPlan(next);
  };

  const understand = () => run(async () => show(await read<Plan>("/plan", { text: words })));

  const usePaper = (file: File) =>
    run(async () => {
      const form = new FormData();
      form.append("file", file);
      show(await read<Plan>("/document", form), file.name);
    });

  const useFile = (file: File) =>
    run(async () => {
      const form = new FormData();
      form.append("file", file);
      const got = await read<{ suppliers: Supplier[]; left_out: number }>("/files", form);
      setSuppliers(got.suppliers);
      setNote(
        got.left_out
          ? `Using the first ${got.suppliers.length} suppliers. ${got.left_out} left out.`
          : `${got.suppliers.length} suppliers read from ${file.name}.`,
      );
    });

  const play = () => run(async () => open((await read<{ id: string }>("/game", {})).id));

  return (
    <>
      <section className="hero">
        <h1>Say it once. Dubash gets you the better price.</h1>
        <div>
          <p>
            It finds suppliers, bargains with four at the same time in Hindi and English, and brings
            the offers back to you.
            {publicDemo &&
              " Free to try, without signing in. On this website an AI plays each supplier, with its own prices, and nobody is phoned."}
          </p>
          <div className="ask">
            <label htmlFor="words">What should Dubash do for you?</label>
            <textarea
              id="words"
              rows={3}
              value={words}
              maxLength={2000}
              placeholder="मुझे शुक्रवार तक 50 प्लास्टिक की कुर्सियाँ चाहिए, एक के 700 रुपये से ज़्यादा नहीं।"
              onChange={(event) => setWords(event.target.value)}
            />
            <div className="row examples">
              <span className="quiet">Try an example:</span>
              {EXAMPLES.map((example) => (
                <button key={example.name} disabled={busy} onClick={() => setWords(example.words)}>
                  {example.name}
                </button>
              ))}
              <button
                disabled={busy}
                onClick={async () => {
                  const reply = await fetch("/example-bill.png");
                  usePaper(new File([await reply.blob()], "example-bill.png"));
                }}
              >
                An old bill
              </button>
            </div>
            <div className="row">
              <Microphone busy={busy} run={run} heard={(text) => setWords(text)} />
              <label className="file" aria-disabled={busy}>
                Use a bill or quote
                <input
                  type="file"
                  accept=".jpg,.jpeg,.png,.pdf"
                  disabled={busy}
                  onChange={(event) => {
                    const file = event.target.files?.[0];
                    event.target.value = "";
                    if (file) usePaper(file);
                  }}
                />
              </label>
              <button className="main push" disabled={busy || !words.trim()} onClick={understand}>
                Make a plan
              </button>
            </div>
            <p className="quiet">
              Ask in Hindi, English, Bengali, Gujarati, Kannada, Malayalam, Marathi, Odia, Punjabi,
              Tamil or Telugu. From a photo of a bill, Dubash looks for the same thing for less.
              {publicDemo && " Leave out private details, such as phone numbers."}
            </p>
          </div>
        </div>
        <Stall />
      </section>

      {!plan && (
        <section className="how">
          {HOW.map(([title, words]) => (
            <div key={title}>
              <h3>{title}</h3>
              <p>{words}</p>
            </div>
          ))}
        </section>
      )}

      {!plan && (
        <section className="play">
          <div>
            <h2>Think you can out-bargain Dubash?</h2>
            <p>
              Be the shopkeeper. Dubash calls your shop to buy for someone else. Get the highest
              price you can, in Hindi or English, then see what the buyer would have paid.
            </p>
          </div>
          <button disabled={busy} onClick={play}>
            Answer the call
          </button>
        </section>
      )}

      {plan && (
        <PlanForm
          key={JSON.stringify(plan)}
          plan={plan}
          suppliers={suppliers}
          setSuppliers={setSuppliers}
          note={note}
          paper={paper}
          run={run}
          useFile={useFile}
          busy={busy}
          canSearch={canSearch}
          canSpeak={canSpeak}
          canCall={canCall}
          start={(card, how) =>
            run(async () => {
              const { id } = await read<{ id: string }>("/tasks", card);
              if (how !== "real") await read(`/tasks/${id}/approve-plan`, { session_type: how });
              open(id);
            })
          }
        />
      )}
    </>
  );
}

function Microphone({
  busy,
  run,
  heard,
}: {
  busy: boolean;
  run: Props["run"];
  heard: (text: string) => void;
}) {
  const [recorder, setRecorder] = useState<MediaRecorder>();
  const timer = useRef(0);
  useEffect(() => () => window.clearTimeout(timer.current), []);

  const begin = () =>
    run(async () => {
      const sound = await navigator.mediaDevices.getUserMedia({ audio: true }).catch(() => {
        throw new Error("The microphone is not available. You can type instead.");
      });
      const next = new MediaRecorder(sound);
      const parts: Blob[] = [];
      const began = performance.now();
      next.ondataavailable = (event) => parts.push(event.data);
      next.onstop = () => {
        window.clearTimeout(timer.current);
        sound.getTracks().forEach((track) => track.stop());
        setRecorder(undefined);
        const seconds = Math.min(30, Math.max(0.1, (performance.now() - began) / 1000));
        run(async () => {
          const form = new FormData();
          form.append("audio", new Blob(parts, { type: next.mimeType }), "task.webm");
          form.append("seconds", String(seconds));
          heard((await read<{ text: string }>("/speech", form)).text);
        });
      };
      next.start();
      timer.current = window.setTimeout(() => next.stop(), MAX_SECONDS * 1000);
      setRecorder(next);
    });

  return recorder ? (
    <button className="recording" onClick={() => recorder.stop()}>
      Stop and use this
    </button>
  ) : (
    <button id="speak" disabled={busy} onClick={begin}>
      Speak instead
    </button>
  );
}

function PlanForm({
  plan,
  suppliers,
  setSuppliers,
  note,
  paper,
  run,
  useFile,
  busy,
  canSearch,
  canSpeak,
  canCall,
  start,
}: {
  plan: Plan;
  suppliers: Supplier[];
  setSuppliers: (suppliers: Supplier[]) => void;
  note: string;
  paper: string;
  run: Props["run"];
  useFile: (file: File) => void;
  busy: boolean;
  canSearch: boolean;
  canSpeak: boolean;
  canCall: boolean;
  start: (card: object, how: How) => void;
}) {
  const [shops, setShops] = useState<Found[]>([]);
  const [card, setCard] = useState({
    job: plan.job,
    user_name: localStorage.getItem("name") ?? "",
    item: plan.item ?? "",
    quantity: plan.quantity?.toString() ?? "",
    needed_by: plan.needed_by ?? "",
    max_price_rupees: plan.max_price_rupees ?? "",
    facts: plan.shareable_facts.join("\n"),
    user_language: plan.user_language,
  });
  const field = (name: keyof typeof card) => ({
    value: card[name],
    onChange: (event: { target: { value: string } }) =>
      setCard({ ...card, [name]: event.target.value }),
  });
  const repair = card.job === "repair";
  const top = useRef<HTMLFormElement>(null);
  useEffect(() => {
    top.current?.scrollIntoView({ block: "start" });
  }, []);
  const change = (index: number, value: Partial<Supplier>) =>
    setSuppliers(suppliers.map((one, at) => (at === index ? { ...one, ...value } : one)));

  return (
    <form
      className="plan"
      ref={top}
      onSubmit={(event) => {
        event.preventDefault();
        localStorage.setItem("name", card.user_name);
        const { facts, ...rest } = card;
        const pressed = (event.nativeEvent as SubmitEvent).submitter as HTMLButtonElement | null;
        const talk = {
          ...rest,
          quantity: repair ? 1 : Number(card.quantity),
          shareable_facts: facts
            .split("\n")
            .map((fact) => fact.trim())
            .filter(Boolean),
          shops: shops.map(({ name, phone, area, source }) => ({ name, phone, area, source })),
        };
        const how = (pressed?.value || "text") as How;
        start({ ...talk, suppliers: how === "real" ? [] : suppliers }, how);
      }}
    >
      <h2>Check the plan</h2>
      {paper && (
        <p>
          Read from {paper}. The price on it is now the most you will pay. Fill in the day, and
          lower the price if you like.
        </p>
      )}
      <div className="fields">
        <label>
          Your name
          <input required maxLength={80} {...field("user_name")} />
        </label>
        <label>
          Kind of chore
          <select {...field("job")}>
            <option value="buy">Buy something</option>
            <option value="repair">Get something repaired</option>
          </select>
        </label>
        <label>
          {repair ? "What needs to be done" : "What to buy"}
          <input required maxLength={100} {...field("item")} />
        </label>
        {!repair && (
          <label>
            How many
            <input required type="number" min={1} max={1000000} {...field("quantity")} />
          </label>
        )}
        <label>
          {repair ? "Visit by" : "Needed by"}
          <input required type="date" {...field("needed_by")} />
        </label>
        <label>
          Report language
          <select {...field("user_language")}>
            {USER_LANGUAGES.map((name) => (
              <option key={name}>{name}</option>
            ))}
          </select>
        </label>
        <label className="private">
          {repair ? "Most you will pay in all (₹)" : "Most you will pay for one (₹)"}
          <input required inputMode="decimal" {...field("max_price_rupees")} />
          <small>Private. Dubash's voice never learns it, so it cannot slip out.</small>
        </label>
        <label className="facts">
          What they may know (one fact on each line)
          <textarea rows={2} {...field("facts")} />
        </label>
      </div>

      {canSearch && (
        <RealSuppliers
          job={card.job}
          item={card.item}
          said={plan.place}
          busy={busy}
          run={run}
          kept={shops}
          keep={setShops}
        />
      )}

      <h3>{repair ? "Who to talk to in this practice" : "Suppliers for this practice"}</h3>
      <p className="quiet">
        These are for practice. Each name is played by an AI with prices near yours, and nobody is
        phoned.
      </p>
      <ol className="suppliers">
        {suppliers.map((supplier, index) => (
          <li key={index}>
            <input
              required
              maxLength={80}
              aria-label={`Supplier ${index + 1} name`}
              value={supplier.name}
              onChange={(event) => change(index, { name: event.target.value })}
            />
            <select
              aria-label={`Supplier ${index + 1} language`}
              value={supplier.language ?? ""}
              onChange={(event) =>
                change(index, { language: (event.target.value || null) as Language | null })
              }
            >
              <option value="">Language not known</option>
              <option>Hindi</option>
              <option>English</option>
            </select>
            <button
              type="button"
              disabled={suppliers.length === 1}
              aria-label={`Remove ${supplier.name}`}
              onClick={() => setSuppliers(suppliers.filter((_, at) => at !== index))}
            >
              Remove
            </button>
          </li>
        ))}
      </ol>
      <div className="row">
        {suppliers.length < MAX_SUPPLIERS && (
          <button
            type="button"
            onClick={() => setSuppliers([...suppliers, { name: "", language: null }])}
          >
            Add a supplier
          </button>
        )}
        <label className="file">
          Read from Excel or CSV
          <input
            type="file"
            accept=".xlsx,.csv"
            onChange={(event) => {
              const file = event.target.files?.[0];
              event.target.value = "";
              if (file) useFile(file);
            }}
          />
        </label>
        <span className="quiet" role="status">
          {note}
        </span>
      </div>
      <div className="decide">
        <button className="main" disabled={busy}>
          Approve and start talking
        </button>
        {canSpeak && (
          <button value="voice" disabled={busy}>
            Approve and talk aloud (paid)
          </button>
        )}
        {canCall && shops.length > 0 && (
          <button value="real" disabled={busy}>
            Make a list to call these {shops.length} real shops
          </button>
        )}
        <span className="quiet">
          Dubash only asks for prices now.{" "}
          {repair ? "Nothing is booked until you say yes." : "You decide on the deal later."}
        </span>
      </div>
    </form>
  );
}

/** Real businesses from the web. Dubash shows them, and does not phone them yet. */
function RealSuppliers({
  job,
  item,
  said,
  busy,
  run,
  kept,
  keep,
}: {
  job: Plan["job"];
  item: string;
  said: string | null;
  busy: boolean;
  run: Props["run"];
  kept: Found[];
  keep: (shops: Found[]) => void;
}) {
  const [place, setPlace] = useState(said ?? "");
  const [found, setFound] = useState<Found[]>();
  const find = () =>
    run(async () => {
      const shops = await read<Found[]>("/suppliers", { job, item, place });
      setFound(shops);
      keep(shops);
    });

  return (
    <section className="real">
      <h3>Real {job === "repair" ? "people for this" : "suppliers"} near you</h3>
      <div className="row">
        <label>
          Area and town
          <input
            maxLength={80}
            placeholder="Malviya Nagar, Jaipur"
            value={place}
            onChange={(event) => setPlace(event.target.value)}
            onKeyDown={(event) => {
              if (event.key !== "Enter") return;
              event.preventDefault();
              if (!busy && item.trim().length > 1 && place.trim().length > 1) find();
            }}
          />
        </label>
        <button
          type="button"
          disabled={busy || item.trim().length < 2 || place.trim().length < 2}
          onClick={find}
        >
          Search the web
        </button>
      </div>
      {found?.length === 0 && (
        <p role="status">No supplier with a clear phone number was found. Try a bigger area.</p>
      )}
      {!!found?.length && (
        <>
          <ul className="found">
            {found.map((one) => (
              <li key={one.phone}>
                <label className="keep">
                  <input
                    type="checkbox"
                    checked={kept.includes(one)}
                    onChange={(event) =>
                      // In the order of the list, whatever is ticked first.
                      keep(
                        found.filter((shop) =>
                          shop === one ? event.target.checked : kept.includes(shop),
                        ),
                      )
                    }
                  />
                  <strong>{one.name}</strong>
                </label>
                <span>{[one.area, one.known_for].filter(Boolean).join(" · ")}</span>
                <a href={`tel:${one.phone}`}>{one.phone}</a>
                <a href={one.source} target="_blank" rel="noreferrer noopener">
                  Seen on {one.site}
                </a>
              </li>
            ))}
          </ul>
          <p className="quiet">
            The ticked ones stay with your request. Check a number on its page before you rely on
            it.
          </p>
        </>
      )}
    </section>
  );
}
