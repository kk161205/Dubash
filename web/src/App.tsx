import { useCallback, useEffect, useState } from "react";
import { read, rupees, type Credits, type Status } from "./api";
import { Agent } from "./Agent";
import { goTo, Home } from "./Home";
import { Mark } from "./Mark";
import { Request } from "./Request";
import { TaskView } from "./TaskView";

export function App() {
  const [task, setTask] = useState(location.hash.slice(1));
  const [status, setStatus] = useState<Status>();
  const [credits, setCredits] = useState<Credits>();
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");

  const run = useCallback((work: () => Promise<void>) => {
    setBusy(true);
    setProblem("");
    work()
      .catch((error: Error) => setProblem(error.message))
      .finally(() => setBusy(false));
  }, []);
  /** A request, "agent" or "plan" for their pages, or nothing for the first page. */
  const open = (id: string) => {
    history.pushState(null, "", id ? `#${id}` : location.pathname);
    setProblem("");
    setTask(id);
    scrollTo(0, 0);
  };
  useEffect(() => {
    const back = () => setTask(location.hash.slice(1));
    addEventListener("popstate", back);
    return () => removeEventListener("popstate", back);
  }, []);

  useEffect(() => {
    if (busy) return;
    Promise.all([read<Status>("/health"), read<Credits>("/credits")])
      .then(([newStatus, newCredits]) => {
        setStatus(newStatus);
        setCredits(newCredits);
      })
      .catch((error: Error) => setProblem(error.message));
  }, [busy, task]);

  // In the Windows app the small window is the first page, so this one shows the steps.
  const first = window.pywebview ? "plan" : "";

  if (task === "agent")
    return (
      <Agent publicDemo={!!status?.public_demo} home={() => open("")} open={(id) => open(id)} />
    );

  const play = () => run(async () => open((await read<{ id: string }>("/game", {})).id));
  return (
    <main>
      <header className="top">
        <button className="brand" onClick={() => open(first)}>
          <Mark /> Dubash
        </button>
        <nav>
          {!task && (
            <>
              <button className="bare" onClick={() => goTo("how")}>
                How it works
              </button>
              <button className="bare" onClick={() => goTo("app")}>
                Windows app
              </button>
            </>
          )}
          {!window.pywebview && (
            <button className="main" onClick={() => open("agent")}>
              Open Dubash
            </button>
          )}
        </nav>
      </header>
      {problem && (
        <p className="notice" role="alert">
          {problem}
        </p>
      )}
      {status && !status.sarvam_key_set && (
        <p className="notice" role="alert">
          {status.public_demo
            ? "The demo is being set up. Come back soon."
            : "Set SARVAM_API_KEY in .env, then restart the server."}
        </p>
      )}
      {!task ? (
        <Home open={open} />
      ) : task !== "plan" ? (
        <TaskView
          canCall={!!status?.can_call}
          key={task}
          id={task}
          busy={busy}
          run={run}
          leave={() => open(first || "agent")}
        />
      ) : (
        <Request
          publicDemo={!!status?.public_demo}
          canSearch={!!status?.can_search}
          canSpeak={!!status?.live_voice_enabled}
          canCall={!!status?.can_call}
          busy={busy}
          run={run}
          open={open}
        />
      )}
      <footer>
        <span>Dubash is an AI. It agrees to nothing until you say yes.</span>
        {!task && (
          <>
            <button onClick={() => open("plan")}>Plan a job step by step</button>
            <button onClick={play} disabled={busy}>
              Be the shopkeeper and bargain against Dubash
            </button>
          </>
        )}
        <a href="https://github.com/kk161205/dubash">Code on GitHub</a>
        {busy && <strong role="status">Working…</strong>}
        {credits && !status?.public_demo && (
          <span>
            {`Estimated spending: ${rupees(credits.spent_today_paise)} of ${rupees(credits.budget_paise)} today, ${rupees(credits.spent_total_paise)} of ${rupees(credits.total_budget_paise)} in all.`}
          </span>
        )}
      </footer>
    </main>
  );
}
