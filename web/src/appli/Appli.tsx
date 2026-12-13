// Application des femmes : parler à Dalila, lui montrer une feuille, revoir son dossier.
// Un écran = une seule action principale, un symbole + un mot pour chaque bouton.
// Sur le téléphone ne restent que l'identifiant d'appareil et « protégé par un code » :
// ni conversation, ni photo, ni code.
import { useCallback, useEffect, useRef, useState } from "react";
import Clavier from "./Clavier";
import { preparerPhoto } from "./photo";
import {
  Appareil,
  Balance,
  Bouee,
  Cadre,
  Calendrier,
  Clavier as SymboleClavier,
  Combine,
  Dossier,
  Effacer,
  Envoyer,
  Fermer,
  Feuille,
  HautParleur,
  IllustrationPhoto,
  Info,
  Main,
  Motif,
  Non,
  Oeil,
  Ondes,
  Oreille,
  Oui,
  Personne,
  Raccroche,
  Repeter,
  Retour,
  Soleil,
} from "./Symboles";
import { LIBELLES_SITUATION, T, VALEURS_SITUATION } from "./textes";
import { deposerPhoto, useAppel, type EtatAppel } from "./useAppel";
import { voix, type CleVoix } from "./voix";

// ----------------------------------------------------------------------------- mémoire locale

const CLE_APPAREIL = "d.a";
const CLE_PROTEGE = "d.p";
const memoire = {
  appareil: () => localStorage.getItem(CLE_APPAREIL),
  protege: () => localStorage.getItem(CLE_PROTEGE) === "1" && !!localStorage.getItem(CLE_APPAREIL),
  garderAppareil: (id: string) => {
    localStorage.setItem(CLE_APPAREIL, id);
    localStorage.removeItem(CLE_PROTEGE);
  },
  proteger: () => localStorage.setItem(CLE_PROTEGE, "1"),
  oublier: () => {
    localStorage.removeItem(CLE_APPAREIL);
    localStorage.removeItem(CLE_PROTEGE);
  },
};

// ----------------------------------------------------------------------------- API

type Textes = { urgence: { numero: string; libelle_darija: string }; droits: Record<string, string> };
type DossierLu = {
  situation: Record<string, string | number | boolean>;
  droits: { droit_id: string; statut: string }[];
  rappels: { date: string; motif: string; etat: string }[];
};
type Reponse<D> = { ok: true; donnees: D } | { ok: false; statut: number };

async function appeler<D>(chemin: string, init: RequestInit & { code?: string } = {}): Promise<Reponse<D>> {
  const { code, ...reste } = init;
  const appareil = memoire.appareil() ?? "";
  try {
    const r = await fetch(chemin, {
      ...reste,
      headers: {
        "X-Appareil": appareil,
        ...(code ? { "X-Code": code } : {}),
        ...(reste.body ? { "Content-Type": "application/json" } : {}),
      },
    });
    if (!r.ok) return { ok: false, statut: r.status };
    return { ok: true, donnees: (r.status === 204 ? null : await r.json()) as D };
  } catch {
    return { ok: false, statut: 0 };
  }
}

const erreurDuCode = (statut: number): [string, CleVoix] =>
  statut === 429 ? [T.codeBloque, "code_bloque"] : statut === 401 ? [T.codeFaux, "code_faux"] : [T.erreur, "erreur"];

// ----------------------------------------------------------------------------- écrans

type Ecran =
  | { nom: "accueil" }
  | { nom: "code"; pour: "appel" | "dossier"; imageId?: string }
  | { nom: "oublie" }
  | { nom: "appel" }
  | { nom: "conseils"; pendantAppel: boolean }
  | { nom: "apercu"; image: Blob; url: string; pendantAppel: boolean }
  | { nom: "choisir"; premier?: string }
  | { nom: "dossier"; donnees: DossierLu; code: string }
  | { nom: "effacer"; code: string }
  | { nom: "message"; texte: string; symbole: "oui" | "info"; voix: CleVoix };

// Ce que l'application lit en arrivant sur un écran (l'appel : c'est Dalila qui parle).
function voixDe(e: Ecran): CleVoix | null {
  switch (e.nom) {
    case "accueil":
      return "accueil";
    case "code":
      return "code_entrer";
    case "oublie":
      return "code_oublie";
    case "conseils":
      return "photo_conseils";
    case "apercu":
      return "photo_apercu";
    case "choisir":
      return e.premier ? "code_confirmer" : "code_choisir";
    case "dossier":
      return "dossier";
    case "effacer":
      return "effacer";
    case "message":
      return e.voix;
    case "appel":
      return null;
  }
}

export default function Appli() {
  const [ecran, setEcran] = useState<Ecran>({ nom: "accueil" });
  const [textes, setTextes] = useState<Textes | null>(null);
  const [erreurCode, setErreurCode] = useState<string | null>(null);
  const [occupe, setOccupe] = useState(false);
  const [enLigne, setEnLigne] = useState(navigator.onLine);
  const choixPhoto = useRef<HTMLInputElement | null>(null);
  const photoPendantAppel = useRef(false);
  const nouvelAppareil = useRef(false);
  const [sonActif, setSonActif] = useState(voix.active);
  const [parlant, setParlant] = useState<CleVoix | null>(null);
  const voixImposee = useRef<CleVoix | null>(null); // une erreur parle à la place de l'écran
  const derniereVoix = useRef<CleVoix | null>(null);

  const dire = useCallback((cle: CleVoix) => {
    derniereVoix.current = cle;
    voix.dire(cle);
  }, []);
  const signaler = (texte: string, cle: CleVoix) => {
    setErreurCode(texte);
    voixImposee.current = cle;
    dire(cle);
  };

  const appel = useAppel(
    useCallback((id: string) => {
      memoire.garderAppareil(id);
      nouvelAppareil.current = true;
    }, []),
  );

  useEffect(() => {
    void appeler<Textes>("/api/appli/textes").then((r) => r.ok && setTextes(r.donnees));
    const maj = () => setEnLigne(navigator.onLine);
    window.addEventListener("online", maj);
    window.addEventListener("offline", maj);
    return () => {
      window.removeEventListener("online", maj);
      window.removeEventListener("offline", maj);
    };
  }, []);

  useEffect(() => voix.ecouter(setParlant), []);

  // Chaque écran se présente à voix haute (sauf si une erreur vient d'être dite).
  useEffect(() => {
    const imposee = voixImposee.current;
    voixImposee.current = null;
    if (imposee) return;
    const cle = voixDe(ecran);
    if (cle) dire(cle);
  }, [ecran, dire]);

  const proposerCode = nouvelAppareil.current && !memoire.protege();
  useEffect(() => {
    if (ecran.nom === "appel" && appel.etat === "fin" && !appel.probleme)
      dire(proposerCode ? "fin_appel_garder" : "fin_appel");
  }, [appel.etat, appel.probleme, ecran.nom, proposerCode, dire]);
  useEffect(() => {
    if (ecran.nom === "appel" && appel.longue) dire("attente_longue");
  }, [appel.longue, ecran.nom, dire]);

  // Fin d'appel : proposer de garder le dossier (seulement pour un dossier neuf, sans code).
  useEffect(() => {
    if (ecran.nom === "appel" && appel.etat === "fin") {
      if (appel.probleme === "ticket") {
        setEcran({ nom: "code", pour: "appel" });
        signaler(T.ticketExpire, "code_entrer");
      } else if (appel.probleme === "connexion") {
        setEcran({ nom: "message", texte: T.connexionImpossible, symbole: "info", voix: "connexion_impossible" });
      }
    }
  }, [appel.etat, appel.probleme, ecran.nom]);

  const allerAccueil = () => {
    appel.raccrocher();
    appel.reinitialiser();
    setErreurCode(null);
    setEcran({ nom: "accueil" });
  };

  // -- actions

  async function lancerAppel(code?: string, imageId?: string) {
    nouvelAppareil.current = false;
    if (code) {
      setOccupe(true);
      const r = await appeler<{ ticket: string }>("/api/appli/ticket", { method: "POST", code });
      setOccupe(false);
      if (!r.ok) {
        signaler(...erreurDuCode(r.statut));
        return;
      }
      setErreurCode(null);
      setEcran({ nom: "appel" });
      void appel.demarrer({ ticket: r.donnees.ticket }, imageId);
    } else {
      setEcran({ nom: "appel" });
      void appel.demarrer({ nouveau: true }, imageId);
    }
  }

  function parler(imageId?: string) {
    if (memoire.protege()) {
      setErreurCode(null);
      setEcran({ nom: "code", pour: "appel", imageId });
    } else void lancerAppel(undefined, imageId);
  }

  async function ouvrirDossier(code: string) {
    setOccupe(true);
    const r = await appeler<DossierLu>("/api/appli/dossier", { code });
    setOccupe(false);
    if (!r.ok) {
      signaler(...erreurDuCode(r.statut));
      return;
    }
    setErreurCode(null);
    setEcran({ nom: "dossier", donnees: r.donnees, code });
  }

  async function choisirCode(code: string) {
    if (ecran.nom !== "choisir") return;
    if (!ecran.premier) {
      setErreurCode(null);
      setEcran({ nom: "choisir", premier: code });
      return;
    }
    if (ecran.premier !== code) {
      signaler(T.codesDifferents, "codes_differents");
      setEcran({ nom: "choisir" });
      return;
    }
    setOccupe(true);
    const r = await appeler<null>("/api/appli/code", { method: "POST", body: JSON.stringify({ code }) });
    setOccupe(false);
    if (r.ok) {
      memoire.proteger();
      setEcran({ nom: "message", texte: T.codeEnregistre, symbole: "oui", voix: "code_enregistre" });
    } else if (r.statut === 409) {
      memoire.oublier();
      setEcran({ nom: "message", texte: T.dossierDisparu, symbole: "info", voix: "dossier_disparu" });
    } else signaler(T.erreur, "erreur");
  }

  async function effacer(code: string) {
    setOccupe(true);
    const r = await appeler<{ efface: boolean }>("/api/appli/dossier", { method: "DELETE", code });
    setOccupe(false);
    if (r.ok || r.statut === 401) {
      memoire.oublier();
      setEcran({ nom: "message", texte: T.efface, symbole: "oui", voix: "efface" });
    } else setEcran({ nom: "message", texte: T.erreur, symbole: "info", voix: "erreur" });
  }

  async function photoChoisie(f: File) {
    setOccupe(true);
    const image = await preparerPhoto(f); // redressée, réduite, en JPEG
    setOccupe(false);
    setEcran({ nom: "apercu", image, url: URL.createObjectURL(image), pendantAppel: photoPendantAppel.current });
  }

  async function envoyerPhoto(image: Blob, pendantAppel: boolean) {
    setOccupe(true);
    if (pendantAppel) {
      await appel.photo(image); // refus : avis affiché dans l'écran d'appel
      setOccupe(false);
      setEcran({ nom: "appel" });
      return;
    }
    const id = await deposerPhoto(image);
    setOccupe(false);
    if (!id) {
      setEcran({ nom: "message", texte: T.photoRefusee, symbole: "info", voix: "photo_refusee" });
      return;
    }
    parler(id);
  }

  // D'abord les conseils (lus à voix haute), puis l'appareil photo.
  const prendrePhoto = (pendantAppel: boolean) => setEcran({ nom: "conseils", pendantAppel });
  const ouvrirAppareil = (pendantAppel: boolean) => {
    photoPendantAppel.current = pendantAppel;
    voix.taire();
    choixPhoto.current?.click();
  };

  // -- rendu

  const urgence = textes?.urgence;
  const afficherRetour = ecran.nom !== "accueil" && ecran.nom !== "appel";

  return (
    <div className="appli">
      {ecran.nom !== "appel" && (
        <header className="bandeau">
          <Motif />
          <div className="bandeau-contenu">
            {afficherRetour ? (
              <button className="bouton-retour" onClick={allerAccueil}>
                <Retour />
                <span>{T.retour}</span>
              </button>
            ) : (
              <span />
            )}
            <span className="marque">
              <span className="marque-bulle" aria-hidden>
                <Ondes />
              </span>
              دليلة
            </span>
            <button
              className={`bouton-ecouter${parlant ? " actif" : ""}`}
              onClick={() => {
                const cle = derniereVoix.current ?? voixDe(ecran);
                if (cle) dire(cle);
              }}
            >
              <HautParleur />
              <span>{T.ecouter}</span>
            </button>
          </div>
        </header>
      )}

      {!enLigne && <p className="hors-ligne">{T.horsLigne}</p>}

      <main className="contenu">
        {ecran.nom === "accueil" && (
          <Accueil
            parlant={parlant}
            dire={dire}
            protege={memoire.protege()}
            parler={() => parler()}
            photo={() => prendrePhoto(false)}
            dossier={() => {
              setErreurCode(null);
              if (memoire.protege()) setEcran({ nom: "code", pour: "dossier" });
              else setEcran({ nom: "message", texte: T.pasDeDossier, symbole: "info", voix: "pas_de_dossier" });
            }}
          />
        )}

        {ecran.nom === "code" && (
          <>
            <Clavier
              titre={T.codeEntrer}
              aide={T.codeAide}
              erreur={erreurCode}
              occupe={occupe}
              surCode={(c) => (ecran.pour === "appel" ? void lancerAppel(c, ecran.imageId) : void ouvrirDossier(c))}
            />
            <button className="lien" onClick={() => setEcran({ nom: "oublie" })}>
              {T.codeOublie}
            </button>
          </>
        )}

        {ecran.nom === "oublie" && (
          <Confirmation
            titre={T.oublieTitre}
            texte={T.oublieTexte}
            oui={T.oublieOui}
            surOui={() => {
              memoire.oublier();
              setEcran({ nom: "accueil" });
            }}
            surNon={() => setEcran({ nom: "accueil" })}
          />
        )}

        {ecran.nom === "appel" && (
          <Appel
            appel={appel}
            photo={() => prendrePhoto(true)}
            fermer={allerAccueil}
            garder={() => {
              setErreurCode(null);
              setEcran({ nom: "choisir" });
            }}
            proposerCode={proposerCode}
          />
        )}

        {ecran.nom === "conseils" && (
          <div className="conseils">
            <h2 className="titre-ecran">{T.conseilsTitre}</h2>
            <IllustrationPhoto />
            <ul className="etapes">
              <li>
                <Soleil />
                <span>{T.conseilLumiere}</span>
              </li>
              <li>
                <Cadre />
                <span>{T.conseilEntiere}</span>
              </li>
              <li>
                <Main />
                <span>{T.conseilImmobile}</span>
              </li>
            </ul>
            <div className="rangee-actions">
              <button className="action principale grande" disabled={occupe} onClick={() => ouvrirAppareil(ecran.pendantAppel)}>
                <Appareil />
                <span>{occupe ? T.chargement : T.prendrePhoto}</span>
              </button>
              {ecran.pendantAppel && (
                <button className="action" onClick={() => setEcran({ nom: "appel" })}>
                  <Retour />
                  <span>{T.retour}</span>
                </button>
              )}
            </div>
          </div>
        )}

        {ecran.nom === "apercu" && (
          <div className="apercu">
            <h2 className="titre-ecran">{T.photoQuestion}</h2>
            <img src={ecran.url} alt="" />
            <div className="rangee-actions">
              <button className="action principale" disabled={occupe} onClick={() => void envoyerPhoto(ecran.image, ecran.pendantAppel)}>
                <Envoyer />
                <span>{occupe ? T.photoEnvoi : T.photoEnvoyer}</span>
              </button>
              <button className="action" disabled={occupe} onClick={() => ouvrirAppareil(ecran.pendantAppel)}>
                <Appareil />
                <span>{T.photoRefaire}</span>
              </button>
            </div>
          </div>
        )}

        {ecran.nom === "choisir" && (
          <Clavier
            titre={ecran.premier ? T.codeConfirmer : T.codeChoisir}
            aide={ecran.premier ? undefined : T.garderTexte}
            erreur={erreurCode}
            occupe={occupe}
            surCode={(c) => void choisirCode(c)}
          />
        )}

        {ecran.nom === "dossier" && (
          <MonDossier
            donnees={ecran.donnees}
            droits={textes?.droits ?? {}}
            effacer={() => setEcran({ nom: "effacer", code: ecran.code })}
          />
        )}

        {ecran.nom === "effacer" && (
          <Confirmation
            titre={T.effacerTitre}
            texte={T.effacerTexte}
            oui={T.effacerOui}
            danger
            surOui={() => void effacer(ecran.code)}
            surNon={allerAccueil}
          />
        )}

        {ecran.nom === "message" && (
          <div className="message">
            <span className={`message-symbole ${ecran.symbole}`}>{ecran.symbole === "oui" ? <Oui /> : <Info />}</span>
            <p>{ecran.texte}</p>
            <button className="action principale" onClick={allerAccueil}>
              <Retour />
              <span>{T.accueil}</span>
            </button>
          </div>
        )}
      </main>

      {urgence && ecran.nom !== "appel" && (
        <div className={`urgence-bloc${parlant === "bouton_urgence" ? " en-lecture" : ""}`}>
          <a className="urgence" href={`tel:${urgence.numero}`}>
            <Bouee />
            <span className="urgence-mot">{T.urgence}</span>
            <span className="urgence-numero" dir="ltr">
              {urgence.numero}
            </span>
            <span className="urgence-aide">{T.urgenceAide}</span>
          </a>
          <BoutonVoix cle="bouton_urgence" dire={dire} />
        </div>
      )}

      {!sonActif && (
        <div className="bienvenue">
          <span className="marque-bulle grande" aria-hidden>
            <Ondes />
          </span>
          <h1>{T.bienvenueTitre}</h1>
          <button
            className="bienvenue-bouton"
            onClick={() => {
              voix.activer(); // pendant le geste : le navigateur autorise le son
              setSonActif(true);
              const cle = voixDe(ecran);
              if (cle) dire(cle);
            }}
          >
            <HautParleur />
            <span>{T.bienvenueBouton}</span>
          </button>
        </div>
      )}

      <input
        ref={choixPhoto}
        type="file"
        accept="image/*"
        capture="environment"
        hidden
        onChange={(e) => {
          const f = e.target.files?.[0];
          e.target.value = "";
          if (f) void photoChoisie(f);
        }}
      />
    </div>
  );
}

// ----------------------------------------------------------------------------- accueil

function BoutonVoix({ cle, dire }: { cle: CleVoix; dire: (c: CleVoix) => void }) {
  return (
    <button className="haut-parleur" onClick={() => dire(cle)} aria-label={T.ecouter}>
      <HautParleur />
    </button>
  );
}

function Accueil({
  parlant,
  dire,
  protege,
  parler,
  photo,
  dossier,
}: {
  parlant: CleVoix | null;
  dire: (c: CleVoix) => void;
  protege: boolean;
  parler: () => void;
  photo: () => void;
  dossier: () => void;
}) {
  return (
    <div className="accueil">
      <p className="salut">{T.bonjour}</p>
      <h1 className="question">{T.question}</h1>

      <div className={`carte-bloc${parlant === "bouton_parler" ? " en-lecture" : ""}`}>
        <button className="carte carte-parler" onClick={parler}>
          <span className="carte-symbole">
            <Combine />
          </span>
          <span className="carte-textes">
            <span className="carte-titre">{T.parler}</span>
            <span className="carte-aide">{T.parlerAide}</span>
          </span>
        </button>
        <BoutonVoix cle="bouton_parler" dire={dire} />
      </div>

      <div className="cartes-paire">
        <div className={`carte-bloc${parlant === "bouton_photo" ? " en-lecture" : ""}`}>
          <button className="carte carte-petite" onClick={photo}>
            <span className="carte-symbole">
              <Appareil />
            </span>
            <span className="carte-titre">{T.photo}</span>
            <span className="carte-aide">{T.photoAide}</span>
          </button>
          <BoutonVoix cle="bouton_photo" dire={dire} />
        </div>
        <div className={`carte-bloc${parlant === "bouton_dossier" ? " en-lecture" : ""}`}>
          <button className="carte carte-petite" onClick={dossier}>
            <span className="carte-symbole">
              <Dossier />
            </span>
            <span className="carte-titre">{T.dossier}</span>
            <span className="carte-aide">{protege ? T.dossierAide : "\u00a0"}</span>
          </button>
          <BoutonVoix cle="bouton_dossier" dire={dire} />
        </div>
      </div>
    </div>
  );
}

// ----------------------------------------------------------------------------- appel

const SYMBOLE_ETAT: Record<EtatAppel, () => JSX.Element> = {
  repos: () => <Combine />,
  connexion: () => <span className="points-attente"><i /><i /><i /></span>,
  ecoute: () => <Oreille />,
  reflechit: () => <span className="points-attente"><i /><i /><i /></span>,
  parle: () => <Ondes />,
  fin: () => <Oui />,
};

function Appel({
  appel,
  photo,
  fermer,
  garder,
  proposerCode,
}: {
  appel: ReturnType<typeof useAppel>;
  photo: () => void;
  fermer: () => void;
  garder: () => void;
  proposerCode: boolean;
}) {
  const [voirTexte, setVoirTexte] = useState(false);
  const [clavier, setClavier] = useState(false);
  const [saisie, setSaisie] = useState("");
  const fin = useRef<HTMLDivElement | null>(null);
  const { etat, micro, niveau } = appel;
  const enCours = etat !== "fin" && etat !== "repos";

  useEffect(() => {
    if (voirTexte) fin.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [appel.lignes, appel.partiel, voirTexte]);

  if (!enCours) {
    return (
      <div className="appel-fin">
        <span className="message-symbole oui">
          <Oui />
        </span>
        <h2 className="titre-ecran">{T.etats.fin}</h2>
        {proposerCode && (
          <div className="garder">
            <p className="garder-titre">{T.garderTitre}</p>
            <p className="aide">{T.garderTexte}</p>
            <button className="action principale" onClick={garder}>
              <Dossier />
              <span>{T.garderOui}</span>
            </button>
          </div>
        )}
        <button className={`action${proposerCode ? "" : " principale"}`} onClick={fermer}>
          <Retour />
          <span>{proposerCode ? T.garderNon : T.accueil}</span>
        </button>
      </div>
    );
  }

  const lecture = appel.document === "lecture" && etat !== "parle";
  const libelle = lecture
    ? T.photoLecture
    : etat === "reflechit" && appel.longue
      ? T.attenteLongue
      : T.etats[etat as Exclude<EtatAppel, "repos">];
  const echelle = etat === "ecoute" ? 1 + niveau * 0.35 : 1;

  return (
    <div className="appel" data-etat={lecture ? "lecture" : etat}>
      <div className="appel-haut">
        {/* Sortie rapide : coupe tout et revient à l'accueil, sans rien proposer. */}
        <button className="bouton-fermer" onClick={fermer} aria-label={T.fermer}>
          <Fermer />
        </button>
        <button className={`bouton-texte${voirTexte ? " actif" : ""}`} onClick={() => setVoirTexte((v) => !v)}>
          <Oeil />
          <span>{voirTexte ? T.cacherTexte : T.montrerTexte}</span>
        </button>
      </div>

      <div className="scene">
        <div className="disque" style={{ transform: `scale(${echelle})` }} aria-hidden>
          {lecture ? <Feuille /> : SYMBOLE_ETAT[etat]()}
        </div>
        <p className="etat-mot" role="status" aria-live="polite">
          {libelle}
        </p>
        {etat === "ecoute" && micro === "actif" && <p className="aide">{T.conseilMicro}</p>}
        {appel.probleme === "photo" && <p className="avis">{T.photoRefusee}</p>}
        {appel.document === "en_attente" && !appel.consentement && <p className="avis">{T.photoEnAttente}</p>}
        {(micro === "refuse" || micro === "indisponible") && (
          <p className="avis">{micro === "refuse" ? T.microRefuse : T.microIndisponible}</p>
        )}
      </div>

      {voirTexte && (
        <div className="fil">
          {appel.lignes.map((l, i) => (
            <p key={i} className={`bulle ${l.qui}`}>
              {l.texte}
            </p>
          ))}
          {appel.partiel && <p className="bulle elle partiel">{appel.partiel}</p>}
          <div ref={fin} />
        </div>
      )}

      {appel.consentement ? (
        <div className="consentement">
          <p className="consentement-titre">
            {T.consentementTitre}
            {appel.document === "en_attente" && <span> {T.consentementPhoto}</span>}
          </p>
          <div className="consentement-boutons">
            <button className="consentement-oui" onClick={() => appel.touche("1")}>
              <Oui />
              <span>{T.consentementOui}</span>
            </button>
            <button className="consentement-non" onClick={() => appel.touche("2")}>
              <Non />
              <span>{T.consentementNon}</span>
            </button>
          </div>
        </div>
      ) : (
      <div className="reponses">
        <Reponse classe="oui" mot={T.reponses.oui} surClic={() => appel.touche("1")}>
          <Oui />
        </Reponse>
        <Reponse classe="non" mot={T.reponses.non} surClic={() => appel.touche("2")}>
          <Non />
        </Reponse>
        <Reponse classe="neutre" mot={T.reponses.repeter} surClic={() => appel.touche("3")}>
          <Repeter />
        </Reponse>
        <Reponse classe="neutre" mot={T.reponses.personne} surClic={() => appel.touche("0")}>
          <Personne />
        </Reponse>
      </div>
      )}

      {clavier && (
        <form
          className="saisie"
          onSubmit={(e) => {
            e.preventDefault();
            const t = saisie.trim();
            if (!t) return;
            appel.texte(t);
            setSaisie("");
          }}
        >
          <input
            dir="auto"
            value={saisie}
            autoFocus
            placeholder={T.clavierIndice}
            aria-label={T.clavier}
            onChange={(e) => setSaisie(e.target.value)}
          />
          <button type="submit" disabled={!saisie.trim()} aria-label={T.envoyer}>
            <Envoyer />
          </button>
        </form>
      )}

      <div className="barre-appel">
        <button className="rond" onClick={photo}>
          <span className="rond-symbole">
            <Feuille />
          </span>
          <span>{T.envoyerPhoto}</span>
        </button>
        <button className="rond raccrocher" onClick={appel.raccrocher}>
          <span className="rond-symbole">
            <Raccroche />
          </span>
          <span>{T.raccrocher}</span>
        </button>
        <button className={`rond${clavier ? " actif" : ""}`} onClick={() => setClavier((c) => !c)}>
          <span className="rond-symbole">
            <SymboleClavier />
          </span>
          <span>{T.clavier}</span>
        </button>
      </div>
    </div>
  );
}

function Reponse({
  classe,
  mot,
  surClic,
  children,
}: {
  classe: string;
  mot: string;
  surClic: () => void;
  children: JSX.Element;
}) {
  return (
    <button
      className={`reponse ${classe}`}
      onClick={() => {
        if ("vibrate" in navigator) navigator.vibrate(15);
        surClic();
      }}
    >
      <span className="reponse-symbole">{children}</span>
      <span>{mot}</span>
    </button>
  );
}

// ----------------------------------------------------------------------------- dossier

function valeurLisible(v: string | number | boolean): string {
  if (typeof v === "boolean") return v ? T.oui : T.non_;
  if (typeof v === "number") return String(v);
  return VALEURS_SITUATION[v] ?? v;
}

const dateLisible = (iso: string) =>
  new Date(`${iso}T12:00:00`).toLocaleDateString("ar-TN", {
    weekday: "long",
    day: "numeric",
    month: "long",
    numberingSystem: "latn",
  } as Intl.DateTimeFormatOptions);

function MonDossier({
  donnees,
  droits,
  effacer,
}: {
  donnees: DossierLu;
  droits: Record<string, string>;
  effacer: () => void;
}) {
  const situation = Object.entries(donnees.situation).filter(([k]) => k in LIBELLES_SITUATION);
  return (
    <div className="dossier">
      <h2 className="titre-ecran">{T.dossier}</h2>

      <section className="rubrique">
        <h3>
          <Personne /> {T.maSituation}
        </h3>
        {situation.length === 0 ? (
          <p className="vide">{T.rien}</p>
        ) : (
          <dl>
            {situation.map(([k, v]) => (
              <div key={k}>
                <dt>{LIBELLES_SITUATION[k]}</dt>
                <dd>{valeurLisible(v)}</dd>
              </div>
            ))}
          </dl>
        )}
      </section>

      <section className="rubrique">
        <h3>
          <Balance /> {T.mesDroits}
        </h3>
        {donnees.droits.length === 0 ? (
          <p className="vide">{T.rien}</p>
        ) : (
          <ul className="droits">
            {donnees.droits.map((d) => (
              <li key={d.droit_id} data-statut={d.statut}>
                <span className="droit-nom">{droits[d.droit_id] ?? d.droit_id}</span>
                <span className="droit-statut">{T.statutDroit[d.statut] ?? ""}</span>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="rubrique">
        <h3>
          <Calendrier /> {T.mesRendezVous}
        </h3>
        {donnees.rappels.length === 0 ? (
          <p className="vide">{T.rien}</p>
        ) : (
          <ul className="rappels">
            {donnees.rappels.map((r, i) => (
              <li key={i}>
                <span className="rappel-date">{dateLisible(r.date)}</span>
                <span dir="auto">{r.motif}</span>
              </li>
            ))}
          </ul>
        )}
      </section>

      <button className="action danger" onClick={effacer}>
        <Effacer />
        <span>{T.effacerTout}</span>
      </button>
    </div>
  );
}

// ----------------------------------------------------------------------------- confirmation

function Confirmation({
  titre,
  texte,
  oui,
  danger,
  surOui,
  surNon,
}: {
  titre: string;
  texte: string;
  oui: string;
  danger?: boolean;
  surOui: () => void;
  surNon: () => void;
}) {
  return (
    <div className="confirmation">
      <h2 className="titre-ecran">{titre}</h2>
      <p>{texte}</p>
      <div className="rangee-actions">
        <button className={`action ${danger ? "danger" : "principale"}`} onClick={surOui}>
          {danger ? <Effacer /> : <Oui />}
          <span>{oui}</span>
        </button>
        <button className="action" onClick={surNon}>
          <Retour />
          <span>{T.non}</span>
        </button>
      </div>
    </div>
  );
}
