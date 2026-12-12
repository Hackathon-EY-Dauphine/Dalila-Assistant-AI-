import { useEffect, useState } from "react";

type Health = {
  status: "ok" | "degraded";
  version: string;
  db: string;
  llm: string;
  asr: string;
};

export default function App() {
  const [health, setHealth] = useState<Health | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    fetch("/health")
      .then((r) => r.json() as Promise<Health>)
      .then(setHealth)
      .catch((e: unknown) => setError(String(e)));
  }, []);

  return (
    <main style={{ fontFamily: "system-ui, sans-serif", padding: 24 }}>
      <h1>Sawti</h1>
      <p>Phase 0 : état des services.</p>
      {error && <p style={{ color: "crimson" }}>API injoignable : {error}</p>}
      {health && <pre>{JSON.stringify(health, null, 2)}</pre>}
    </main>
  );
}
