import { lazy, Suspense, useCallback, useEffect, useState } from "react";
import { IconeGraphique, IconePouls, IconeTelephone, Logo } from "./components/Icones";
import Phone from "./pages/Phone";
import "./styles.css";

// Chargées seulement quand on les ouvre : la page téléphone (celle de l'appel) démarre plus vite.
const Dashboard = lazy(() => import("./pages/Dashboard"));
const EtatServices = lazy(() => import("./pages/EtatServices"));

export type Etat = "ok" | "error" | "not_configured" | "not_loaded";
export type Health = { status: "ok" | "degraded"; version: string; db: Etat; llm: Etat; asr: Etat };

type Page = "telephone" | "ministere" | "etat";
const PAGES: { id: Page; libelle: string; Icone: typeof IconeTelephone }[] = [
  { id: "telephone", libelle: "Appel", Icone: IconeTelephone },
  { id: "ministere", libelle: "Écran ministère", Icone: IconeGraphique },
  { id: "etat", libelle: "État des services", Icone: IconePouls },
];
const pageDepuisUrl = (): Page => {
  const h = location.hash.slice(1);
  return PAGES.some((p) => p.id === h) ? (h as Page) : "telephone";
};

// État global des services, interrogé au chargement puis toutes les 30 s.
function useSante() {
  const [sante, setSante] = useState<Health | null>(null);
  const [erreur, setErreur] = useState(false);
  const rafraichir = useCallback(() => {
    fetch("/health")
      .then((r) => r.json() as Promise<Health>)
      .then((h) => {
        setSante(h);
        setErreur(false);
      })
      .catch(() => setErreur(true));
  }, []);
  useEffect(() => {
    rafraichir();
    const id = setInterval(rafraichir, 30_000);
    return () => clearInterval(id);
  }, [rafraichir]);
  return { sante, erreur, rafraichir };
}

export default function App() {
  // La page est dans l'URL (#telephone, #ministere, #etat) : lien direct pour la démo.
  // L'adresse fait foi : onglets, liens #… et bouton « Précédent » passent tous par hashchange.
  const [page, setPageEtat] = useState<Page>(pageDepuisUrl);
  useEffect(() => {
    const suivre = () => setPageEtat(pageDepuisUrl());
    window.addEventListener("hashchange", suivre);
    return () => window.removeEventListener("hashchange", suivre);
  }, []);
  const setPage = (p: Page) => {
    if (location.hash !== `#${p}`) location.hash = p;
    setPageEtat(p);
  };
  const { sante, erreur, rafraichir } = useSante();
  const classeSante = erreur ? "critique" : !sante ? "" : sante.status === "ok" ? "bon" : "attention";
  const texteSante = erreur
    ? "API injoignable"
    : !sante
      ? "Vérification…"
      : sante.status === "ok"
        ? "Services opérationnels"
        : "Services partiels";

  return (
    <>
      <header className="entete">
        <div className="entete-interieur">
          <a className="marque" href="#telephone">
            <Logo className="marque-logo" />
            <span className="marque-nom">
              <strong>Dalila</strong>
              <span lang="ar">دليلة</span>
            </span>
          </a>
          <nav className="onglets" aria-label="Pages">
            {PAGES.map(({ id, libelle, Icone }) => (
              <button
                key={id}
                aria-label={libelle}
                aria-current={page === id ? "page" : undefined}
                onClick={() => setPage(id)}
              >
                <Icone />
                <span className="libelle-long">{libelle}</span>
              </button>
            ))}
          </nav>
          <button className="sante" onClick={() => setPage("etat")} title="Voir l'état des services">
            <span className={`point ${classeSante}`} />
            {texteSante}
          </button>
        </div>
      </header>

      <main>
        <Suspense fallback={<p className="chargement">Chargement…</p>}>
          {page === "telephone" && <Phone />}
          {page === "ministere" && <Dashboard />}
          {page === "etat" && <EtatServices sante={sante} erreur={erreur} rafraichir={rafraichir} />}
        </Suspense>
      </main>
    </>
  );
}
