// Écran ministère : statistiques anonymes (GET /api/stats/agregats, contrat AVANCEMENT §5.6).
// Jamais de dossier individuel ; toute case < seuil arrive « masquée » (null) depuis le serveur.
// Accès par rôle (phase 8) : jeton ministère ou admin pour les agrégats, juriste ou admin pour la
// file des questions sans fiche. Le jeton reste dans l'onglet (sessionStorage), jamais dans l'URL.
import { useEffect, useMemo, useState } from "react";
import Barres from "../components/Barres";

type Case = { nombre: number | null };
type Agregats = {
  du: string;
  au: string;
  seuil_masquage: number;
  types: Record<string, string>;
  droits: Record<string, string>;
  totaux: (Case & { type: string })[];
  par_jour: (Case & { jour: string; type: string })[];
  par_droit: (Case & { droit_id: string })[];
  par_gouvernorat: (Case & { gouvernorat: string | null; type: string })[];
  par_tranche_age: (Case & { tranche_age: string | null; type: string })[];
};

const PERIODES = [7, 30, 90] as const;
const COLONNES_GOUV = ["droit_eligible", "urgence", "transfert_humain"] as const;
const TRANCHES: Record<string, string> = {
  moins_18: "moins de 18 ans",
  "18_29": "18 – 29 ans",
  "30_44": "30 – 44 ans",
  "45_59": "45 – 59 ans",
  "60_plus": "60 ans et plus",
};

// Ordre des âges (celui de content/stats.yaml), « non renseigné » à la fin.
const rangTranche = (t: string | null) => {
  const i = t === null ? -1 : Object.keys(TRANCHES).indexOf(t);
  return i === -1 ? Number.MAX_SAFE_INTEGER : i;
};

function isoLocal(d: Date): string {
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

function joursEntre(du: string, au: string): string[] {
  const sortie: string[] = [];
  const d = new Date(`${du}T12:00:00`);
  const fin = new Date(`${au}T12:00:00`);
  while (d <= fin) {
    sortie.push(isoLocal(d));
    d.setDate(d.getDate() + 1);
  }
  return sortie;
}

const nombre = (n: number | null, seuil: number) => (n === null ? `< ${seuil}` : n.toLocaleString("fr-FR"));
const nomGouv = (g: string | null) =>
  g === null ? "non renseigné" : g.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());

// Appels par jour : une seule série, une barre par jour ; un jour masqué est une marque grise, pas un zéro.
function SerieJours({ a }: { a: Agregats }) {
  const [survol, setSurvol] = useState<number | null>(null);
  const [tableau, setTableau] = useState(false);
  const jours = joursEntre(a.du, a.au);
  const valeurs = new Map(a.par_jour.filter((c) => c.type === "appel").map((c) => [c.jour, c.nombre]));
  const points = jours.map((j) => ({ jour: j, valeur: valeurs.has(j) ? valeurs.get(j)! : 0 }));
  const max = Math.max(1, ...points.map((p) => p.valeur ?? 0));
  const fmt = (j: string) => new Date(`${j}T12:00:00`).toLocaleDateString("fr-FR", { day: "numeric", month: "short" });

  return (
    <section className="carte">
      <header className="carte-titre">
        <h3>Appels par jour</h3>
        <button className="lien" onClick={() => setTableau((t) => !t)}>
          {tableau ? "Voir le graphique" : "Voir le tableau"}
        </button>
      </header>
      {tableau ? (
        <table className="tableau">
          <thead>
            <tr>
              <th>Jour</th>
              <th>Appels</th>
            </tr>
          </thead>
          <tbody>
            {points.map((p) => (
              <tr key={p.jour}>
                <td>{fmt(p.jour)}</td>
                <td className={p.valeur === null ? "masque" : ""}>{nombre(p.valeur, a.seuil_masquage)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        <>
          <div className="colonnes" onMouseLeave={() => setSurvol(null)}>
            <span className="colonnes-max">{max.toLocaleString("fr-FR")}</span>
            {points.map((p, i) => (
              <div
                key={p.jour}
                className="colonne-zone"
                onMouseEnter={() => setSurvol(i)}
                aria-label={`${fmt(p.jour)} : ${nombre(p.valeur, a.seuil_masquage)} appels`}
              >
                {p.valeur === null ? (
                  <span className="colonne masquee" />
                ) : (
                  <span className="colonne" style={{ height: `${(p.valeur / max) * 100}%` }} />
                )}
              </div>
            ))}
            {survol !== null && (
              <div
                className="info-bulle"
                style={{ left: `${((survol + 0.5) / points.length) * 100}%` }}
              >
                <b>{fmt(points[survol].jour)}</b>
                <br />
                {nombre(points[survol].valeur, a.seuil_masquage)} appels
              </div>
            )}
          </div>
          <div className="colonnes-axe petit">
            <span>{fmt(a.du)}</span>
            <span>{fmt(a.au)}</span>
          </div>
          <p className="petit">
            <span className="echantillon masquee" /> jour masqué (moins de {a.seuil_masquage} appels, ou masqué pour
            protéger un autre jour)
          </p>
        </>
      )}
    </section>
  );
}

type QuestionFrequente = { question_fr: string; nombre: number; dernier_jour: string };

const CLE_JETON = "sawti_jeton";

function messageAcces(statut: number): string {
  if (statut === 401) return "jeton d'accès manquant ou invalide";
  if (statut === 403) return "ce rôle n'a pas accès à ces statistiques";
  return `erreur ${statut}`;
}

export default function Dashboard() {
  const [periode, setPeriode] = useState<(typeof PERIODES)[number]>(30);
  const [a, setA] = useState<Agregats | null>(null);
  const [questions, setQuestions] = useState<QuestionFrequente[] | null>(null);
  const [erreur, setErreur] = useState<string | null>(null);
  const [jeton, setJeton] = useState(() => sessionStorage.getItem(CLE_JETON) ?? "");
  const [saisie, setSaisie] = useState(jeton);
  const [questionsRefusees, setQuestionsRefusees] = useState(false);

  function valider(e: React.FormEvent) {
    e.preventDefault();
    sessionStorage.setItem(CLE_JETON, saisie.trim());
    setJeton(saisie.trim());
  }

  useEffect(() => {
    setA(null);
    setQuestions(null);
    if (!jeton) {
      setErreur("saisir un jeton d'accès");
      return;
    }
    const entetes = { Authorization: `Bearer ${jeton}` };
    const au = new Date();
    const du = new Date();
    du.setDate(au.getDate() - (periode - 1));
    setErreur(null);
    fetch(`/api/stats/agregats?du=${isoLocal(du)}&au=${isoLocal(au)}`, { headers: entetes })
      .then(async (r) => {
        if (r.status === 401 || r.status === 403) throw new Error(messageAcces(r.status));
        if (!r.ok) throw new Error(`${r.status} ${(await r.text()).slice(0, 200)}`);
        return r.json() as Promise<Agregats>;
      })
      .then(setA)
      .catch((e: unknown) => setErreur(String(e)));
    fetch(`/api/stats/questions-sans-fiche?du=${isoLocal(du)}&au=${isoLocal(au)}`, { headers: entetes })
      .then((r) => {
        setQuestionsRefusees(r.status === 401 || r.status === 403);
        return r.ok ? (r.json() as Promise<{ questions: QuestionFrequente[] }>) : null;
      })
      .then((q) => setQuestions(q?.questions ?? null))
      .catch(() => setQuestions(null));
  }, [periode, jeton]);

  const gouvernorats = useMemo(() => {
    if (!a) return [];
    const lignes = new Map<string | null, Record<string, number | null>>();
    for (const c of a.par_gouvernorat) {
      if (!lignes.has(c.gouvernorat)) lignes.set(c.gouvernorat, {});
      lignes.get(c.gouvernorat)![c.type] = c.nombre;
    }
    return [...lignes.entries()]
      .filter(([, v]) => COLONNES_GOUV.some((t) => t in v))
      .sort(([ga, va], [gb, vb]) => {
        if (ga === null) return 1;
        if (gb === null) return -1;
        return (vb.droit_eligible ?? 0) - (va.droit_eligible ?? 0);
      });
  }, [a]);

  const seuil = a?.seuil_masquage ?? 5;
  const total = (type: string) => a?.totaux.find((t) => t.type === type)?.nombre ?? 0;

  return (
    <div className="dashboard">
      <p className="bandeau-fictif" role="note">
        <span aria-hidden>⚠</span>
        <span>
          Données fictives, générées par <code>scripts/seed_demo.py</code> pour la démonstration. Aucune donnée
        réelle, aucun dossier individuel.
        </span>
      </p>

      <div className="filtres">
        <div>
          <h2>Écran ministère</h2>
          <p className="petit">Statistiques anonymes des appels à Dalila, agrégées et masquées sous le seuil.</p>
        </div>
        <form className="jeton" onSubmit={valider}>
          <label>
            Jeton d'accès{" "}
            <input
              type="password"
              autoComplete="off"
              value={saisie}
              onChange={(e) => setSaisie(e.target.value)}
              placeholder="ministère, juriste ou admin"
            />
          </label>
          <button type="submit">Valider</button>
        </form>
        <div className="segmente" role="group" aria-label="Période">
          {PERIODES.map((p) => (
            <button key={p} className={p === periode ? "actif" : ""} onClick={() => setPeriode(p)}>
              {p} jours
            </button>
          ))}
        </div>
      </div>

      {erreur && <p className="erreur">Statistiques indisponibles : {erreur}</p>}
      {a && (
        <>
          <div className="tuiles">
            {Object.entries(a.types).map(([type, libelle]) => (
              <div className="tuile" key={type}>
                <span className="tuile-valeur">{nombre(total(type), seuil)}</span>
                <span className="tuile-titre">{libelle}</span>
              </div>
            ))}
          </div>

          <SerieJours a={a} />

          <div className="grille-2">
            <section className="carte">
              <h3>Droits trouvés, par droit</h3>
              <Barres
                barres={a.par_droit.map((c) => ({
                  cle: c.droit_id,
                  libelle: a.droits[c.droit_id] ?? c.droit_id,
                  valeur: c.nombre,
                }))}
                libelleMasque={`masqué (< ${seuil})`}
              />
              <p className="petit">Un droit est compté une fois par appel, quand le moteur de règles le juge possible.</p>
            </section>

            <section className="carte">
              <h3>Droits trouvés, par âge</h3>
              <Barres
                barres={a.par_tranche_age
                  .filter((c) => c.type === "droit_eligible")
                  .sort((x, y) => rangTranche(x.tranche_age) - rangTranche(y.tranche_age))
                  .map((c) => ({
                    cle: c.tranche_age ?? "inconnu",
                    libelle: c.tranche_age ? (TRANCHES[c.tranche_age] ?? c.tranche_age) : "non renseigné",
                    valeur: c.nombre,
                  }))}
                libelleMasque={`masqué (< ${seuil})`}
              />
            </section>
          </div>

          <section className="carte">
            <h3>Par gouvernorat</h3>
            <table className="tableau">
              <thead>
                <tr>
                  <th>Gouvernorat</th>
                  {COLONNES_GOUV.map((t) => (
                    <th key={t}>{a.types[t]}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {gouvernorats.map(([g, v]) => (
                  <tr key={g ?? "inconnu"}>
                    <td>{nomGouv(g)}</td>
                    {COLONNES_GOUV.map((t) => {
                      const n = t in v ? v[t] : 0;
                      return (
                        <td key={t} className={n === null ? "masque" : ""}>
                          {nombre(n, seuil)}
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </section>

          {questionsRefusees && (
            <p className="petit">Questions sans fiche : réservées aux rôles juriste et admin.</p>
          )}
          {questions && (
            <section className="carte">
              <h3>Questions sans fiche (pour les juristes)</h3>
              {questions.length === 0 ? (
                <p className="petit">Aucune question hors catalogue sur la période.</p>
              ) : (
                <table className="tableau">
                  <thead>
                    <tr>
                      <th>Question (reformulée par l'agent, sans donnée personnelle)</th>
                      <th>Nombre</th>
                      <th>Dernière fois</th>
                    </tr>
                  </thead>
                  <tbody>
                    {questions.slice(0, 15).map((q) => (
                      <tr key={q.question_fr}>
                        <td>{q.question_fr}</td>
                        <td>{q.nombre}</td>
                        <td>{new Date(`${q.dernier_jour}T12:00:00`).toLocaleDateString("fr-FR")}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
              <p className="petit">
                Questions que Dalila a dû chercher sur les sites officiels faute de fiche validée : la file à
                transformer en fiches.
              </p>
            </section>
          )}

          <p className="petit">
            Période du {new Date(`${a.du}T12:00:00`).toLocaleDateString("fr-FR")} au{" "}
            {new Date(`${a.au}T12:00:00`).toLocaleDateString("fr-FR")}. Toute case inférieure à {seuil} est masquée («
            &lt; {seuil} ») ; quand une seule case d'un groupe est masquée, la plus petite autre l'est aussi, pour qu'on
            ne puisse pas la retrouver par soustraction. Les événements ne contiennent ni nom, ni téléphone, ni
            identifiant : seulement le type, le droit, le gouvernorat, la tranche d'âge et le jour.
          </p>
        </>
      )}
    </div>
  );
}
