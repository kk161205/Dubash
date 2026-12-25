import { useEffect, useRef, useState } from "react";
import { read, type Language, type Plan, type Supplier } from "./api";

const MAX_SECONDS = 29;
const MAX_SUPPLIERS = 4;
const EXAMPLE: Supplier[] = ["Sharma Furniture", "City Chairs", "Gupta Traders", "Verma Stores"].map(
  (name) => ({ name, language: "Hindi" }),
);

const EXAMPLES = [
  {
    name: "हिन्दी में",
    words:
      "मुझे एक हफ़्ते में 50 प्लास्टिक की कुर्सियाँ चाहिए, एक के 700 रुपये से ज़्यादा नहीं।",
  },
  {
    name: "In English",
    words: "I need 50 plastic chairs within a week, at most 700 rupees for each one.",
  },
];

type Props = { busy: boolean; run: (work: () => Promise<void>) => void; open: (id: string) => void };

export function Request({ busy, run, open }: Props) {
  const [words, setWords] = useState("");
  const [plan, setPlan] = useState<Plan>();
  const [suppliers, setSuppliers] = useState<Supplier[]>(EXAMPLE);
  const [note, setNote] = useState("");

  const understand = () =>
    run(async () => setPlan(await read<Plan>("/plan", { text: words })));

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

  return (
    <>
      <section className="ask">
        <label htmlFor="words">What should Dubash get for you?</label>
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
        </div>
        <div className="row">
          <Microphone busy={busy} run={run} heard={(text) => setWords(text)} />
          <button className="main" disabled={busy || !words.trim()} onClick={understand}>
            Make a plan
          </button>
        </div>
      </section>

      {plan && (
        <PlanForm
          key={JSON.stringify(plan)}
          plan={plan}
          suppliers={suppliers}
          setSuppliers={setSuppliers}
          note={note}
          useFile={useFile}
          busy={busy}
          start={(card) =>
            run(async () => {
              const { id } = await read<{ id: string }>("/tasks", card);
              await read(`/tasks/${id}/approve-plan`, { session_type: "text" });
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
    <button disabled={busy} onClick={begin}>
      Speak instead
    </button>
  );
}

function PlanForm({
  plan,
  suppliers,
  setSuppliers,
  note,
  useFile,
  busy,
  start,
}: {
  plan: Plan;
  suppliers: Supplier[];
  setSuppliers: (suppliers: Supplier[]) => void;
  note: string;
  useFile: (file: File) => void;
  busy: boolean;
  start: (card: object) => void;
}) {
  const [card, setCard] = useState({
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
  const change = (index: number, value: Partial<Supplier>) =>
    setSuppliers(suppliers.map((one, at) => (at === index ? { ...one, ...value } : one)));

  return (
    <form
      className="plan"
      onSubmit={(event) => {
        event.preventDefault();
        localStorage.setItem("name", card.user_name);
        const { facts, ...rest } = card;
        start({
          ...rest,
          quantity: Number(card.quantity),
          shareable_facts: facts.split("\n").map((fact) => fact.trim()).filter(Boolean),
          suppliers,
        });
      }}
    >
      <h2>Check the plan</h2>
      <div className="fields">
        <label>
          Your name
          <input required maxLength={80} {...field("user_name")} />
        </label>
        <label>
          What to buy
          <input required maxLength={100} {...field("item")} />
        </label>
        <label>
          How many
          <input required type="number" min={1} max={1000000} {...field("quantity")} />
        </label>
        <label>
          Needed by
          <input required type="date" {...field("needed_by")} />
        </label>
        <label className="private">
          Most you will pay for one (₹)
          <input required inputMode="decimal" {...field("max_price_rupees")} />
          <small>Private. Dubash's voice never learns it, so it cannot slip out.</small>
        </label>
        <label>
          Report language
          <select {...field("user_language")}>
            <option>Hindi</option>
            <option>English</option>
          </select>
        </label>
        <label className="wide">
          What suppliers may know (one fact on each line)
          <textarea rows={2} {...field("facts")} />
        </label>
      </div>

      <h3>Suppliers</h3>
      <p className="quiet">
        These are practice suppliers. Each name is played by an AI, and nobody is phoned.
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
        <span className="quiet">Dubash only asks for prices now. You decide on the deal later.</span>
      </div>
    </form>
  );
}
