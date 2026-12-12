import { useEffect, useState } from "react";
import Dashboard from "./pages/Dashboard";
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

type Page = "telephone" | "ministere" | "etat";
const PAGES: readonly Page[] = ["telephone", "ministere", "etat"];
const pageDepuisUrl = (): Page => {
  const h = location.hash.slice(1);
  return (PAGES as readonly string[]).includes(h) ? (h as Page) : "telephone";
};

export default function App() {
  // La page est dans l'URL (#telephone, #ministere, #etat) : lien direct pour la démo.
  const [page, setPageEtat] = useState<Page>(pageDepuisUrl);
  const setPage = (p: Page) => {
    history.replaceState(null, "", `#${p}`);
    setPageEtat(p);
  };
  return (
    <main>
      <nav>
        <strong>Sawti</strong>
        <button className={page === "telephone" ? "actif" : ""} onClick={() => setPage("telephone")}>
          Téléphone
        </button>
        <button className={page === "ministere" ? "actif" : ""} onClick={() => setPage("ministere")}>
          Écran ministère
        </button>
        <button className={page === "etat" ? "actif" : ""} onClick={() => setPage("etat")}>
          État des services
        </button>
      </nav>
      {page === "telephone" && <Phone />}
      {page === "ministere" && <Dashboard />}
      {page === "etat" && <Etat />}
    </main>
  );
}
