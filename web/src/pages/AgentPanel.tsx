// Panneau agent (pour l'équipe et le jury) : ce que fait l'agent à chaque tour, en direct.
// Outils appelés, verdicts du vérificateur, réponses fixes de sécurité, latences par étape.
// Elle n'entend que la darija ; tout ce qui est ici est en français et ne lui est jamais montré.
import { memo } from "react";
import Barres, { type Barre } from "../components/Barres";

export type Outil = { nom: string; duree_ms: number; resume: string };
export type Verdict = { accepte: boolean; motifs: string[] };
export type Latences = { etapes: Record<string, number>; total: number };

export type TourPanneau = {
  n: number;
  elle?: string;
  compris?: string;
  nature?: string;
  fr?: string;
  alerte?: string | null;
  repli?: boolean;
  outils: Outil[];
  verdicts: Verdict[];
  latences?: Latences;
};

type Props = {
  tours: TourPanneau[];
  config: { micro: boolean; agent: boolean } | null;
  journal: string[];
};

// Ordre du chemin d'un tour ; les étapes internes de l'agent sont en retrait.
const ETAPES: { cle: string; libelle: string; retrait?: boolean }[] = [
  { cle: "asr", libelle: "Reconnaissance vocale" },
  { cle: "agent", libelle: "Agent (total)" },
  { cle: "securite", libelle: "Contrôle de sécurité", retrait: true },
  { cle: "agent_llm", libelle: "LLM", retrait: true },
  { cle: "outils", libelle: "Outils MCP", retrait: true },
  { cle: "verificateur", libelle: "Vérificateur", retrait: true },
  { cle: "tts", libelle: "Synthèse vocale (1re phrase)" },
];

function barresLatences(l: Latences): Barre[] {
  const connues = ETAPES.filter((e) => e.cle in l.etapes).map((e) => ({
    cle: e.cle,
    libelle: e.libelle,
    retrait: e.retrait,
    valeur: l.etapes[e.cle],
  }));
  const autres = Object.entries(l.etapes)
    .filter(([k]) => !ETAPES.some((e) => e.cle === k))
    .map(([k, v]) => ({ cle: k, libelle: k, valeur: v }));
  return [...connues, ...autres];
}

function Tuile({ titre, valeur }: { titre: string; valeur: string }) {
  return (
    <div className="tuile">
      <span className="tuile-valeur">{valeur}</span>
      <span className="tuile-titre">{titre}</span>
    </div>
  );
}

// Couleur de la bordure : alerte de sécurité > repli > refus corrigé > accepté.
function issue(t: TourPanneau): string {
  if (t.alerte) return "critique";
  if (t.repli) return "attention";
  if (t.verdicts.some((v) => !v.accepte)) return "attention";
  return t.verdicts.length > 0 ? "bon" : "";
}

const CarteTour = memo(function CarteTour({ t }: { t: TourPanneau }) {
  return (
    <article className={`carte-tour ${issue(t)}`}>
      <header>
        <strong>Tour {t.n}</strong>
        {t.nature && <span className="pastille">{t.nature}</span>}
        {t.alerte === "urgence" && <span className="statut critique">⚠ Urgence (sans LLM)</span>}
        {t.alerte === "effacer" && <span className="statut critique">🗑 Effacement (sans LLM)</span>}
        {t.repli && <span className="statut attention">↺ Repli : fiche validée</span>}
        {t.latences && <span className="petit droite">{t.latences.total.toLocaleString("fr-FR")} ms</span>}
      </header>
      {t.elle && (
        <p className="tour-elle" dir="rtl">
          {t.elle}
        </p>
      )}
      {t.compris && (
        <p className="petit">
          <b>Compris :</b> {t.compris}
        </p>
      )}
      {t.outils.length > 0 && (
        <ul className="tour-outils">
          {t.outils.map((o, i) => {
            const enErreur = o.resume.includes("-> erreur");
            return (
              <li key={i} title={o.resume}>
                <span className={enErreur ? "statut critique" : "statut bon"}>{enErreur ? "✗ erreur" : "✓"}</span>
                <code>{o.nom}</code>
                <span className="petit">{o.duree_ms} ms</span>
              </li>
            );
          })}
        </ul>
      )}
      {t.verdicts.map((v, i) => (
        <p key={i} className="tour-verdict">
          {v.accepte ? (
            <span className="statut bon">✓ Vérificateur : accepté</span>
          ) : (
            <span className="statut critique">✗ Vérificateur : refusé</span>
          )}
          {!v.accepte && <span className="petit"> {v.motifs.join(" ; ")}</span>}
        </p>
      ))}
      {t.fr && (
        <p className="petit">
          <b>Dalila (fr) :</b> {t.fr}
        </p>
      )}
    </article>
  );
});

function AgentPanel({ tours, config, journal }: Props) {
  const dernier = [...tours].reverse().find((t) => t.latences);
  const nbOutils = tours.reduce((n, t) => n + t.outils.length, 0);
  const nbRefus = tours.reduce((n, t) => n + t.verdicts.filter((v) => !v.accepte).length, 0);

  return (
    <aside className="debug" aria-label="Panneau agent">
      <div className="debug-entete">
        <h2>Panneau agent</h2>
        {config && (
          <span className="puces">
            <span className="puce">
              <span className={`point ${config.micro ? "bon" : "critique"}`} /> Micro
            </span>
            <span className="puce">
              <span className={`point ${config.agent ? "bon" : "critique"}`} /> Agent
            </span>
          </span>
        )}
        <p className="petit">Pour l'équipe et le jury, jamais montré à l'utilisatrice. Données fictives uniquement.</p>
      </div>

      <div className="tuiles">
        <Tuile titre="tours" valeur={String(tours.length)} />
        <Tuile titre="appels d'outils" valeur={String(nbOutils)} />
        <Tuile titre="refus du vérificateur" valeur={String(nbRefus)} />
        <Tuile
          titre="dernier tour (ms)"
          valeur={dernier?.latences ? dernier.latences.total.toLocaleString("fr-FR") : "—"}
        />
      </div>

      <section>
        <h3 className="section-titre">Latences du dernier tour</h3>
        {dernier?.latences ? (
          <Barres barres={barresLatences(dernier.latences)} unite=" ms" />
        ) : (
          <p className="petit">—</p>
        )}
      </section>

      <section>
        <h3 className="section-titre">Tours, le plus récent en haut</h3>
        <div className="tours">
          {tours.length === 0 && <p className="vide">Aucun tour pour l'instant. Lancez un appel à gauche.</p>}
          {[...tours].reverse().map((t) => (
            <CarteTour key={t.n} t={t} />
          ))}
        </div>
      </section>

      {journal.length > 0 && (
        <details className="journal-bloc">
          <summary>Journal technique ({journal.length})</summary>
          <ul className="journal">
            {journal.map((j, i) => (
              <li key={i}>{j}</li>
            ))}
          </ul>
        </details>
      )}
    </aside>
  );
}

// Le texte partiel de la transcription change à chaque mot : memo évite de redessiner le panneau.
export default memo(AgentPanel);
