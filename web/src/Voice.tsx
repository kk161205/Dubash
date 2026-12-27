import { useCallback, useEffect, useRef, useState } from "react";
import { call, read, rupees } from "./api";
import { EXAMPLES } from "./examples";
import { Mascot, Microphone, type Mood as Pose } from "./Mascot";

type Step = { who: string; state: string; price_paise: number | null };
type PastJob = { item: string; quantity: number; best: string; supplier: string };
type Memory = {
  name?: string;
  place?: string;
  language?: string;
  likes: string[];
  jobs: PastJob[];
};
type Now = {
  state: "idle" | "asking" | "working" | "deciding" | "confirming" | "done";
  say: { number: number; text: string; language: string; listen: boolean };
  task: string | null;
  steps: Step[];
  about: { name?: string; place?: string; language?: string };
  memory: Memory;
};
type Mood = "quiet" | "asking" | "listening" | "thinking" | "speaking";

const MAX_SECONDS = 28;
// Speech is over after this much silence. Nobody spoke at all after the longer time.
// People stop in the middle of a sentence to think, so it is not short.
const SILENCE_MS = 2300;
const NOBODY_MS = 7000;
const LOUD = 0.018;
const REST_AFTER_MS = 12000;

const ENGLISH = {
  live: "talking",
  offer: "offer in",
  no_offer: "no offer",
  busy: "busy, will call back",
  human: "wants you",
  recording_refused: "refused recording",
  ended: "ended early",
  asking: "Please allow the microphone",
  listening: "I am listening",
  thinking: "One moment",
  heard: "You said",
  looking: "Looking for real shops near you",
  none: "No real shops found near you",
  one: "Found 1 real shop near you",
  many: "Found # real shops near you",
  yes: "Yes, go ahead",
  no: "No",
  back: "Welcome back#. What can I do for you?",
  again: "Same as last time",
  sameAgain: "Do the same as last time again, please.",
};
/** A person who asks in Hindi reads Hindi. The other languages keep English labels for now. */
const HINDI: typeof ENGLISH = {
  live: "बात हो रही है",
  offer: "दाम मिल गया",
  no_offer: "बात नहीं बनी",
  busy: "व्यस्त, फिर बात होगी",
  human: "आपसे बात करना चाहते हैं",
  recording_refused: "रिकॉर्डिंग से मना किया",
  ended: "बात अधूरी रही",
  asking: "माइक्रोफ़ोन की अनुमति दीजिए",
  listening: "बोलिए, मैं सुन रही हूँ",
  thinking: "एक पल",
  heard: "आपने कहा",
  looking: "आपके पास की असली दुकानें ढूँढ रही हूँ",
  none: "आपके पास कोई असली दुकान नहीं मिली",
  one: "आपके पास 1 असली दुकान मिली",
  many: "आपके पास # असली दुकानें मिलीं",
  yes: "हाँ, आगे बढ़िए",
  no: "नहीं",
  back: "फिर से स्वागत है#। बताइए, क्या करना है?",
  again: "पिछली बार जैसा",
  sameAgain: "पिछली बार जैसा ही फिर से कर दीजिए।",
};

const KEPT = "dubash-memory";

/** The website deletes a visitor's data soon, so this browser keeps the memory and brings it back. */
async function keepMemory(next: Now): Promise<Now> {
  const { memory } = next;
  if (memory.likes.length || memory.jobs.length) {
    localStorage.setItem(KEPT, JSON.stringify(memory));
    return next;
  }
  const kept: Memory | null = JSON.parse(localStorage.getItem(KEPT) ?? "null");
  const lost =
    kept &&
    (kept.likes.length ||
      kept.jobs.length ||
      (kept.name && !memory.name) ||
      (kept.place && !memory.place));
  if (lost) return read<Now>("/assistant/memory", kept);
  if (memory.name || memory.place) localStorage.setItem(KEPT, JSON.stringify(memory));
  return next;
}

/** Records until the person stops speaking. Returns nothing if nobody spoke. */
async function listen(
  ready: () => void,
  loudness: (level: number) => void,
  stop: AbortSignal,
): Promise<{ sound: Blob; seconds: number } | undefined> {
  const stream = await navigator.mediaDevices.getUserMedia({
    audio: { echoCancellation: true, noiseSuppression: true },
  });
  const context = new AudioContext();
  // The browser may have asked for permission first. Only now can it hear.
  if (!stop.aborted) ready();
  try {
    const meter = context.createAnalyser();
    meter.fftSize = 1024;
    context.createMediaStreamSource(stream).connect(meter);
    const samples = new Float32Array(meter.fftSize);
    const recorder = new MediaRecorder(stream);
    const pieces: Blob[] = [];
    recorder.ondataavailable = (event) => pieces.push(event.data);
    const ended = new Promise((done) => (recorder.onstop = done));
    const began = performance.now();
    let spoke = 0;
    let last = began;
    recorder.start();
    while (!stop.aborted) {
      await new Promise((next) => setTimeout(next, 50));
      meter.getFloatTimeDomainData(samples);
      const level = Math.sqrt(samples.reduce((sum, one) => sum + one * one, 0) / samples.length);
      loudness(Math.min(1, level * 9));
      const now = performance.now();
      if (level > LOUD) {
        spoke += 50;
        last = now;
      }
      if (now - began > MAX_SECONDS * 1000) break;
      // A click or a cough is shorter than a word.
      if (spoke > 200 ? now - last > SILENCE_MS : now - began > NOBODY_MS) break;
    }
    recorder.stop();
    await ended;
    const seconds = Math.min(MAX_SECONDS, (performance.now() - began) / 1000);
    if (stop.aborted || spoke <= 200) return;
    return { sound: new Blob(pieces, { type: recorder.mimeType }), seconds };
  } finally {
    loudness(0);
    stream.getTracks().forEach((track) => track.stop());
    context.close();
  }
}

type Props = {
  /** On the website it is a part of the page. In the Windows app it is a window of its own. */
  inPage?: boolean;
  work?: string;
  seeWork?: (task: string) => void;
};

export function Voice({ inPage, work, seeWork }: Props) {
  const [now, setNow] = useState<Now>();
  const [mood, setMood] = useState<Mood>("quiet");
  const [heard, setHeard] = useState("");
  const [problem, setProblem] = useState("");
  const [typed, setTyped] = useState("");
  const [settings, setSettings] = useState(false);
  const orb = useRef<HTMLButtonElement>(null);
  const player = useRef<HTMLAudioElement>(null);
  const hearing = useRef<AbortController>(undefined);
  const noMicrophone = useRef(false);
  // Someone who types does not want the microphone to open after each answer.
  const spokeLast = useRef(false);
  const said = useRef<number>(undefined);
  const moodNow = useRef<Mood>("quiet");
  const feel = useCallback((next: Mood) => {
    moodNow.current = next;
    setMood(next);
  }, []);

  const send = useCallback(
    async (work: () => Promise<Now & { heard?: string }>) => {
      feel("thinking");
      setProblem("");
      try {
        const next = await work();
        if (next.heard) setHeard(next.heard);
        setNow(await keepMemory(next));
      } catch (error) {
        setProblem((error as Error).message);
      }
      if (moodNow.current === "thinking") feel("quiet");
    },
    [feel],
  );

  const start = useCallback(async () => {
    if (moodNow.current === "thinking") return;
    if (moodNow.current === "listening" || moodNow.current === "asking") {
      hearing.current?.abort();
      return;
    }
    player.current?.pause();
    setHeard("");
    setTyped("");
    setProblem("");
    feel("asking");
    const control = (hearing.current = new AbortController());
    let spoken;
    try {
      spoken = await listen(
        () => feel("listening"),
        (level) => orb.current?.style.setProperty("--level", level.toFixed(3)),
        control.signal,
      );
    } catch {
      noMicrophone.current = true;
      setProblem(
        inPage
          ? "The microphone is blocked here. Type below, or allow it in your browser."
          : "Dubash cannot use the microphone. Allow it in Windows, or type below.",
      );
    }
    if (!spoken) {
      feel("quiet");
      return;
    }
    const form = new FormData();
    form.append("audio", spoken.sound, "words.webm");
    form.append("seconds", spoken.seconds.toFixed(1));
    spokeLast.current = true;
    await send(() => read("/assistant/hear", form));
  }, [feel, send, inPage]);

  // The shortcut key in Windows calls this.
  useEffect(() => {
    window.dubashListen = start;
    return () => void delete window.dubashListen;
  }, [start]);

  // At rest there is nothing new to hear, so it asks rarely.
  const pace = !now || now.state === "idle" || now.state === "done" ? 10000 : 1000;
  useEffect(() => {
    let stopped = false;
    let timer = 0;
    const look = async () => {
      try {
        const next = await keepMemory(await read<Now>("/assistant"));
        if (!stopped) setNow(next);
      } catch (error) {
        if (!stopped) setProblem((error as Error).message);
      }
      if (!stopped) timer = window.setTimeout(look, pace);
    };
    look();
    return () => {
      stopped = true;
      window.clearTimeout(timer);
    };
  }, [pace]);

  // Say each new line once, then listen if Dubash asked something.
  const number = now?.say.number;
  useEffect(() => {
    if (number === undefined || !now) return;
    const first = said.current === undefined;
    if (said.current === number) return;
    said.current = number;
    if (first || !number) return;
    const asks =
      now.state === "asking" || now.state === "deciding" || (now.say.listen && spokeLast.current);
    if (["listening", "asking"].includes(moodNow.current)) hearing.current?.abort();
    window.pywebview?.api.come_back();
    (async () => {
      try {
        const sound = URL.createObjectURL(await (await call(`/assistant/voice/${number}`)).blob());
        const audio = player.current!;
        audio.src = sound;
        feel("speaking");
        const over = new Promise((done) => {
          audio.onended = audio.onpause = audio.onerror = done;
        });
        await audio.play();
        await over;
        URL.revokeObjectURL(sound);
        if (moodNow.current !== "speaking") return;
        feel("quiet");
        // Only if it was heard to the end. A tap on Dubash cuts it off and listens by itself.
        // Without a microphone, the person answers on the screen.
        if (asks && audio.ended && !noMicrophone.current) start();
      } catch {
        // The words are on the screen, so the person can still read and answer.
        if (moodNow.current === "speaking") feel("quiet");
      }
    })();
  }, [number, now, feel, start]);

  // With nothing to do, the window goes away. The shortcut key brings it back.
  const resting = mood === "quiet" && !typed && !settings && !problem;
  useEffect(() => {
    if (!resting || !now?.say.number || !["idle", "done"].includes(now.state)) return;
    const timer = window.setTimeout(() => window.pywebview?.api.rest(), REST_AFTER_MS);
    return () => window.clearTimeout(timer);
  }, [resting, now?.state, now?.say.number]);

  const answer = (text: string) => {
    hearing.current?.abort();
    player.current?.pause();
    spokeLast.current = false;
    setHeard(text);
    send(() => read("/assistant/say", { text }));
  };

  const busy = now?.state === "working" || now?.state === "confirming";
  const look = mood === "quiet" && busy ? "working" : mood;
  const pose: Pose =
    look === "asking" || look === "listening"
      ? "listen"
      : look === "thinking" || look === "working" || look === "speaking"
        ? "talk"
        : now?.state === "deciding" || now?.state === "asking"
          ? "ask"
          : now?.state === "done"
            ? "done"
            : "rest";
  const label = now?.about.language === "Hindi" ? HINDI : ENGLISH;
  const words =
    look === "asking" || look === "listening" || look === "thinking"
      ? label[look]
      : now?.say.text ||
        (now?.memory.name || now?.memory.jobs.length
          ? label.back.replace("#", now.memory.name ? `, ${now.memory.name}` : "")
          : inPage
            ? "Ask me anything, or tell me what you need."
            : "Press Ctrl+Alt+D anywhere, or tap me, and say what you need.");

  return (
    <section
      id="speak"
      className={inPage ? "voice in-page" : "voice"}
      data-look={look}
      data-steps={!!now?.steps.length}
    >
      <header className="pywebview-drag-region">
        <strong className="brand">Dubash</strong>
        <button onClick={() => setSettings(!settings)} aria-expanded={settings}>
          About you
        </button>
        {now?.task && (inPage || window.pywebview) && (
          <button
            onClick={() =>
              inPage ? seeWork!(work ? "" : now.task!) : window.pywebview!.api.details(now.task!)
            }
          >
            {work ? "Hide the work" : "See the work"}
          </button>
        )}
        {window.pywebview && <button onClick={() => window.pywebview!.api.rest()}>Hide</button>}
      </header>

      {settings ? (
        <About
          memory={now?.memory ?? { likes: [], jobs: [] }}
          inPage={inPage}
          update={setNow}
          close={() => setSettings(false)}
        />
      ) : (
        <>
          <button className="orb" ref={orb} onClick={start} aria-label="Speak to Dubash">
            <Mascot mood={pose} />
          </button>
          <div className="line">
            {heard && look !== "listening" && (
              <p className="heard">
                {label.heard}: {heard}
              </p>
            )}
            <p
              className={words.length > 160 ? "long" : ""}
              role="status"
              lang={words === now?.say.text ? now.say.language : "en"}
            >
              {words}
            </p>
            {inPage && look === "quiet" && now?.state === "idle" && !now.say.text && (
              <>
                <button className="main speak" onClick={start}>
                  <Microphone />
                  <span>
                    Tap and speak <span lang="hi">दबाइए और बोलिए</span>
                  </span>
                </button>
                <p className="heard">
                  Say what, how many, your area and your highest price. For example:
                  <br />
                  <q lang="hi">
                    मुझे इंदिरानगर, बेंगलुरु में 50 कुर्सियाँ चाहिए, एक के 700 रुपये तक।
                  </q>
                </p>
              </>
            )}
            {problem && <p role="alert">{problem}</p>}
          </div>
          {!!now?.steps.length && (
            <ul className="steps">
              {now.steps.map((step) => (
                <li key={step.who} data-state={step.state}>
                  {step.who === "shops" ? (
                    <span>
                      {step.state === "live"
                        ? label.looking
                        : step.state === "0"
                          ? label.none
                          : step.state === "1"
                            ? label.one
                            : label.many.replace("#", step.state)}
                    </span>
                  ) : (
                    <>
                      <span>
                        {step.who}{" "}
                        <small>AI, {label[step.state as keyof typeof label] ?? step.state}</small>
                      </span>
                      {step.price_paise && <strong>{rupees(step.price_paise)}</strong>}
                    </>
                  )}
                </li>
              ))}
            </ul>
          )}
          {inPage && now?.state === "idle" && (
            <div className="row examples">
              {!!now.memory.jobs.length && (
                <button onClick={() => answer(label.sameAgain)}>
                  {label.again}: {now.memory.jobs.at(-1)!.item}
                </button>
              )}
              {EXAMPLES.map((example) => (
                <button key={example.name} onClick={() => answer(example.words)}>
                  {example.name}
                </button>
              ))}
            </div>
          )}
          {now?.state === "deciding" && look !== "thinking" && (
            <div className="answers">
              <button className="main" onClick={() => answer("Yes")}>
                {label.yes}
              </button>
              <button onClick={() => answer("No")}>{label.no}</button>
            </div>
          )}
          <form
            onSubmit={(event) => {
              event.preventDefault();
              const text = typed.trim();
              if (!text) return;
              setTyped("");
              answer(text);
            }}
          >
            <input
              aria-label="Type instead"
              placeholder="Or type here"
              value={typed}
              maxLength={2000}
              onChange={(event) => setTyped(event.target.value)}
            />
            {typed.trim() ? (
              <button className="main">Send</button>
            ) : (
              <button
                type="button"
                className={look === "listening" ? "main round" : "round"}
                onClick={start}
                aria-label={look === "listening" ? "Stop listening" : "Speak to Dubash"}
              >
                <Microphone />
              </button>
            )}
          </form>
        </>
      )}
      <audio ref={player} />
    </section>
  );
}

type AboutProps = {
  memory: Memory;
  inPage?: boolean;
  update: (next: Now) => void;
  close: () => void;
};

function About({ memory, inPage, update, close }: AboutProps) {
  const [name, setName] = useState(memory.name ?? "");
  const [place, setPlace] = useState(memory.place ?? "");
  const [problem, setProblem] = useState("");
  return (
    <form
      className="about"
      onSubmit={(event) => {
        event.preventDefault();
        read("/assistant/about", { name, place })
          .then(close)
          .catch((error: Error) => setProblem(error.message));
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
        {inPage
          ? "This memory stays in this browser. The website deletes its own copy after about two hours without use."
          : "This memory stays on this computer."}
      </p>
      {problem && <p role="alert">{problem}</p>}
      <button className="main">Keep this</button>
      <button
        type="button"
        onClick={() => {
          call("/assistant/memory", undefined, "DELETE")
            .then((reply) => reply.json())
            .then((next: Now) => {
              localStorage.removeItem(KEPT);
              update(next);
              close();
            })
            .catch((error: Error) => setProblem(error.message));
        }}
      >
        Forget everything
      </button>
    </form>
  );
}
