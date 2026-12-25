import { useCallback, useEffect, useState } from "react";
import { read, rupees, type Credits, type Status } from "./api";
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

  return (
    <main>
      <header className="top">
        <h1>
          Dubash <span lang="hi">दो भाषा</span>
        </h1>
        <p>You say it once. Dubash does the talking.</p>
      </header>
      {problem && <p role="alert">{problem}</p>}
      {status && !status.sarvam_key_set && (
        <p role="alert">Set SARVAM_API_KEY in .env, then restart the server.</p>
      )}
      {task ? (
        <TaskView key={task} id={task} busy={busy} run={run} leave={() => open("")} />
      ) : (
        <Request busy={busy} run={run} open={open} />
      )}
      <footer>
        {busy && <span role="status">Working… </span>}
        {credits &&
          `Estimated spending: ${rupees(credits.spent_today_paise)} of ${rupees(credits.budget_paise)} today, ${rupees(credits.spent_total_paise)} of ${rupees(credits.total_budget_paise)} in all.`}
      </footer>
    </main>
  );
}
