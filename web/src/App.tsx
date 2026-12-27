import { useCallback, useEffect, useState } from "react";
import { read, rupees, type Credits, type Status } from "./api";
import { goTo, Home } from "./Home";
import { Logo } from "./Mascot";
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
  /** A request, "plan" for the page with every step, or nothing for the first page. */
  const open = (id: string) => {
    history.replaceState(null, "", id ? `#${id}` : location.pathname);
    setProblem("");
    setTask(id);
  };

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

  return (
    <main>
      <header className="top">
        {task ? (
          <button className="brand" onClick={() => open(first)}>
            <Logo /> Dubash
          </button>
        ) : (
          <strong className="brand">
            <Logo /> Dubash
          </strong>
        )}
        <span lang="hi">दो भाषा</span>
        {!task && (
          <nav>
            <button onClick={() => goTo("how")}>How it works</button>
            <button onClick={() => goTo("app")}>Windows app</button>
            <button className="main" onClick={() => goTo("speak")}>
              Try it
            </button>
          </nav>
        )}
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
        <Home
          publicDemo={!!status?.public_demo}
          canCall={!!status?.can_call}
          busy={busy}
          run={run}
          open={open}
        />
      ) : task !== "plan" ? (
        <TaskView
          canCall={!!status?.can_call}
          key={task}
          id={task}
          busy={busy}
          run={run}
          leave={() => open(first)}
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
