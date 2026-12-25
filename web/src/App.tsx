import { useEffect, useState } from "react";

type Status = {
  sarvam_key_set: boolean;
  voice_agent_set: boolean;
  live_voice_enabled: boolean;
};
type Credits = {
  spent_today_paise: number;
  budget_paise: number;
  spent_total_paise: number;
  total_budget_paise: number;
};

async function load<T>(path: string): Promise<T> {
  const reply = await fetch(path);
  if (!reply.ok) throw new Error(`The server answered ${reply.status}`);
  return reply.json();
}

const rupees = (paise: number) =>
  (paise / 100).toLocaleString("en-IN", { style: "currency", currency: "INR" });

export function App() {
  const [status, setStatus] = useState<Status>();
  const [credits, setCredits] = useState<Credits>();
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    Promise.all([load<Status>("/api/health"), load<Credits>("/api/credits")])
      .then(([newStatus, newCredits]) => {
        setStatus(newStatus);
        setCredits(newCredits);
      })
      .catch(() => setFailed(true));
  }, []);

  return (
    <main>
      <h1>Dubash</h1>
      <p>You say it once. Dubash makes the call.</p>
      {failed && <p role="alert">The Dubash server is not answering. Start it, then reload.</p>}
      {status && credits && (
        <dl>
          <dt>Sarvam key</dt>
          <dd>{status.sarvam_key_set ? "Found" : "Missing"}</dd>
          <dt>Voice agent</dt>
          <dd>{status.voice_agent_set ? "Set up" : "Not set up yet"}</dd>
          <dt>Live voice</dt>
          <dd>{status.live_voice_enabled ? "On, uses credits" : "Off"}</dd>
          <dt>Estimated spending today</dt>
          <dd>
            {rupees(credits.spent_today_paise)} of {rupees(credits.budget_paise)}
          </dd>
          <dt>Estimated spending in all</dt>
          <dd>
            {rupees(credits.spent_total_paise)} of {rupees(credits.total_budget_paise)}
          </dd>
        </dl>
      )}
    </main>
  );
}
