import { useEffect, useState } from "react";
import Phone from "./pages/Phone";
import "./styles.css";

type Health = {
  status: "ok" | "degraded";
  version: string;
  db: string;
  llm: string;
  asr: string;
};

function Etat() {
  const [health, setHealth] = useState<Health | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    fetch("/health")
      .then((r) => r.json() as Promise<Health>)
      .then(setHealth)
      .catch((e: unknown) => setError(String(e)));
  }, []);

  return (
    <section className="etat-services">
      <h2>État des services</h2>
      {error && <p className="erreur">API injoignable : {error}</p>}
      {health && <pre>{JSON.stringify(health, null, 2)}</pre>}
    </section>
  );
}

export default function App() {
  const [page, setPage] = useState<"telephone" | "etat">("telephone");
  return (
    <main>
      <nav>
        <strong>Sawti</strong>
        <button className={page === "telephone" ? "actif" : ""} onClick={() => setPage("telephone")}>
          Téléphone
        </button>
        <button className={page === "etat" ? "actif" : ""} onClick={() => setPage("etat")}>
          État des services
        </button>
      </nav>
      {page === "telephone" ? <Phone /> : <Etat />}
    </main>
  );
}
