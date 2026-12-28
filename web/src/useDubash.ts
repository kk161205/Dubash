import { useCallback, useEffect, useRef, useState } from "react";
import { call, read, type Job, type Plan } from "./api";
import type { Labels } from "./labels";

type Step = { who: string; state: string; price_paise: number | null };
/** The offer that waits for a yes or no. */
export type Deal = {
  // "1 kg" and "10 kg", for a thing that is not sold by the piece.
  one?: string | null;
  all?: string | null;
  supplier: string;
  price_paise: number;
  quantity: number;
  total_paise: number;
  // With GST and delivery, as far as the supplier named them. Older talks do not have it.
  all_in_total_paise?: number;
  delivery_date: string;
  job: Job;
};
type PastJob = { item: string; quantity: number; best: string; supplier: string };
export type Memory = {
  name?: string;
  place?: string;
  language?: string;
  likes: string[];
  jobs: PastJob[];
};
export type Line = {
  who: "you" | "dubash";
  text: string;
  language: string;
  task: string | null;
  offer: Deal | null;
};
export type Now = {
  // Changes when the server was restarted and has forgotten this conversation.
  born: string;
  request: string[];
  state: "idle" | "asking" | "working" | "deciding" | "confirming" | "done";
  say: { number: number; text: string; language: string; listen: boolean };
  task: string | null;
  steps: Step[];
  about: { name?: string; place?: string; language?: string };
  memory: Memory;
  // When the person told Dubash to forget them.
  forgot?: string | null;
  chat: Line[];
};
export type Mood = "quiet" | "asking" | "listening" | "thinking" | "speaking";

const MAX_SECONDS = 28;
// Speech is over after this much silence. Nobody spoke at all after the longer time.
// People stop in the middle of a sentence to think, so it is not short.
const SILENCE_MS = 2300;
const NOBODY_MS = 7000;
const LOUD = 0.018;
const REST_AFTER_MS = 12000;

const KEPT = "dubash-memory";
const TALK = "dubash-talk";
const FORGOT = "dubash-forgot";
const MOST_LINES = 40;
const TALK_LASTS_MS = 12 * 60 * 60 * 1000;

type Talk = {
  born: string;
  at: number;
  lines: Pick<Line, "who" | "text" | "language">[];
  request: string[];
  working: boolean;
};

/** A restart of the server ends the talk there, so this browser brings it back. */
async function keepTalk(next: Now): Promise<Now> {
  const kept: Talk | null = JSON.parse(localStorage.getItem(TALK) ?? "null");
  const lost = kept && kept.born !== next.born && !next.chat.length && !next.task;
  if (lost && kept.lines.length && Date.now() - kept.at < TALK_LASTS_MS) {
    const { lines, request, working } = kept;
    next = await read<Now>("/assistant/memory", { ...next.memory, lines, request, working });
  }
  const talk: Talk = {
    born: next.born,
    at: Date.now(),
    lines: next.chat.slice(-MOST_LINES).map(({ who, text, language }) => ({ who, text, language })),
    request: next.request,
    working: ["working", "deciding", "confirming"].includes(next.state),
  };
  localStorage.setItem(TALK, JSON.stringify(talk));
  return next;
}

/** What Dubash says now, with everything that a restart made it forget. */
async function fresh(): Promise<Now> {
  return keepTalk(await keepMemory(await read<Now>("/assistant")));
}

/** The website deletes a visitor's data soon, so this browser keeps the memory and brings it back. */
async function keepMemory(next: Now): Promise<Now> {
  const { memory } = next;
  if (next.forgot && localStorage.getItem(FORGOT) !== next.forgot) {
    localStorage.removeItem(KEPT);
    localStorage.setItem(FORGOT, next.forgot);
  }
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

/** Everything between this page and Dubash: the conversation, the microphone and the voice.
 * `busy` holds the Windows app open while the person looks at something else in it. */
export function useDubash(app: boolean, busy: boolean) {
  const [now, setNow] = useState<Now>();
  const [mood, setMood] = useState<Mood>("quiet");
  // The words that were just sent, until the answer brings the whole conversation.
  const [sent, setSent] = useState("");
  const [problem, setProblem] = useState("");
  const [typed, setTyped] = useState("");
  const meter = useRef<HTMLElement>(null);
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
    async (work: () => Promise<Now>, words = "") => {
      feel("thinking");
      setProblem("");
      try {
        // After a restart, Dubash must know the conversation before it hears the next words.
        await fresh();
        setNow(await keepTalk(await keepMemory(await work())));
      } catch (error) {
        setProblem((error as Error).message);
        // Nothing arrived, so the person need not type it again.
        setTyped(words);
      }
      setSent("");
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
    setTyped("");
    setProblem("");
    feel("asking");
    const control = (hearing.current = new AbortController());
    let spoken;
    try {
      spoken = await listen(
        () => feel("listening"),
        (level) => meter.current?.style.setProperty("--level", level.toFixed(3)),
        control.signal,
      );
    } catch {
      noMicrophone.current = true;
      setProblem(
        app
          ? "Dubash cannot use the microphone. Allow it in Windows, or type below."
          : "The microphone is blocked here. Type below, or allow it in your browser.",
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
  }, [feel, send, app]);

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
    let offline = "";
    const look = async () => {
      try {
        const next = await fresh();
        if (!stopped) {
          setNow(next);
          // The connection is back, so an old complaint about it can go.
          setProblem((now) => (now === offline ? "" : now));
          offline = "";
        }
      } catch (error) {
        offline = (error as Error).message;
        if (!stopped) setProblem(offline);
      }
      if (!stopped) timer = window.setTimeout(look, pace);
    };
    look();
    return () => {
      stopped = true;
      window.clearTimeout(timer);
    };
  }, [pace]);

  /** Says the newest line, and listens after it if Dubash asked something. */
  const speak = useCallback(
    async (number: number, asks: boolean) => {
      if (["listening", "asking"].includes(moodNow.current)) hearing.current?.abort();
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
        // Only if it was heard to the end. A tap on the microphone cuts it off and listens by itself.
        // Without a microphone, the person answers on the screen.
        if (asks && audio.ended && !noMicrophone.current) start();
      } catch {
        // The words are on the screen, so the person can still read and answer.
        if (moodNow.current === "speaking") feel("quiet");
      }
    },
    [feel, start],
  );

  // Say each new line once. Someone who types reads the answer, and can still ask to hear it.
  const number = now?.say.number;
  useEffect(() => {
    if (number === undefined || !now) return;
    const first = said.current === undefined;
    if (said.current === number) return;
    said.current = number;
    if (first || !number || !now.say.text) return;
    window.pywebview?.api.come_back();
    if (!app && !spokeLast.current) return;
    speak(
      number,
      now.state === "asking" || now.state === "deciding" || (now.say.listen && spokeLast.current),
    );
  }, [number, now, app, speak]);

  // With nothing to do, the window goes away. The shortcut key brings it back.
  const resting = mood === "quiet" && !typed && !busy && !problem;
  useEffect(() => {
    if (!resting || !now?.say.number || !["idle", "done"].includes(now.state)) return;
    const timer = window.setTimeout(() => window.pywebview?.api.rest(), REST_AFTER_MS);
    return () => window.clearTimeout(timer);
  }, [resting, now?.state, now?.say.number]);

  const quiet = () => {
    hearing.current?.abort();
    player.current?.pause();
  };
  const answer = (text: string) => {
    quiet();
    spokeLast.current = false;
    setSent(text);
    send(() => read("/assistant/say", { text }), text);
  };
  const startOver = () => {
    quiet();
    send(() => read("/assistant/new", {}));
  };
  /** An old bill becomes a request for the same thing for less. */
  const useBill = (file: File, label: Labels) => {
    quiet();
    spokeLast.current = false;
    setSent(file.name);
    send(async () => {
      const form = new FormData();
      form.append("file", file);
      const plan = await read<Plan>("/document", form);
      const parts = [
        plan.job === "buy" && plan.quantity ? `${plan.quantity} ${plan.item}` : plan.item,
        plan.max_price_rupees &&
          (plan.job === "buy" ? label.most : label.mostInAll).replace(
            "#",
            `₹${plan.max_price_rupees}`,
          ),
        plan.place,
      ];
      const text = `${label.fromBill}: ${parts.filter(Boolean).join(", ")}`;
      setSent(text);
      return read<Now>("/assistant/say", { text });
    });
  };
  const forget = async () => {
    const next: Now = await (await call("/assistant/memory", undefined, "DELETE")).json();
    localStorage.removeItem(KEPT);
    localStorage.removeItem(TALK);
    setNow(next);
  };

  return {
    now,
    mood,
    sent,
    problem,
    typed,
    setTyped,
    meter,
    player,
    start,
    speak,
    answer,
    startOver,
    useBill,
    forget,
  };
}
