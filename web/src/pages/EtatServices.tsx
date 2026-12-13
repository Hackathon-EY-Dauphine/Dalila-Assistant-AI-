// État des services (GET /health) : une carte par composant, lisible d'un coup d'œil.
import type { Etat, Health } from "../App";
import { IconeActualiser } from "../components/Icones";

const COMPOSANTS: { cle: "db" | "llm" | "asr"; nom: string; role: string }[] = [
  { cle: "db", nom: "Base de données", role: "Dossiers chiffrés et statistiques anonymes" },
  { cle: "llm", nom: "Modèle de langue", role: "Mène l'entretien en darija" },
  { cle: "asr", nom: "Reconnaissance vocale", role: "LinTO ar-tn, sur le serveur" },
];

const LIBELLES: Record<Etat, { texte: string; classe: string }> = {
  ok: { texte: "Opérationnel", classe: "bon" },
  error: { texte: "En erreur", classe: "critique" },
  not_configured: { texte: "Non configuré", classe: "attention" },
  not_loaded: { texte: "Non chargé", classe: "attention" },
};

type Props = { sante: Health | null; erreur: boolean; rafraichir: () => void };

export default function EtatServices({ sante, erreur, rafraichir }: Props) {
  return (
    <section className="etat-services">
      <div className="carte-titre">
        <h2>État des services</h2>
        <button className="lien" onClick={rafraichir}>
          <IconeActualiser width={14} height={14} style={{ verticalAlign: "-2px", marginRight: 4 }} />
          Actualiser
        </button>
      </div>
      {erreur && <p className="erreur">API injoignable : vérifier qu'uvicorn est lancé sur le port 8000.</p>}
      {!sante && !erreur && <p className="petit">Vérification…</p>}
      {sante && (
        <>
          <div className="services">
            {COMPOSANTS.map((c) => {
              const l = LIBELLES[sante[c.cle]];
              return (
                <div className="service" key={c.cle}>
                  <span className={`point ${l.classe}`} />
                  <div>
                    <strong>{c.nom}</strong>
                    <span className={`statut ${l.classe}`}>{l.texte}</span>
                    <br />
                    <span>{c.role}</span>
                  </div>
                </div>
              );
            })}
          </div>
          <p className="petit">
            Version {sante.version} · état global : {sante.status === "ok" ? "opérationnel" : "partiel"} · actualisé
            toutes les 30 s.
          </p>
        </>
      )}
    </section>
  );
}
