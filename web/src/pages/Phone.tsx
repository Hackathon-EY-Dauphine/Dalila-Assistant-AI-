// Page « téléphone » : un appel à Sawti dans le navigateur (contrat WS /ws/call, AVANCEMENT §5.4).
// Elle entend seulement la darija ; le panneau agent à droite (français, outils, latences) est pour l'équipe.
import { useEffect, useRef, useState } from "react";
import AgentPanel, { type Latences, type Outil, type TourPanneau, type Verdict } from "./AgentPanel";

type Etat = "repos" | "connexion" | "ecoute" | "reflechit" | "parle" | "fin";

type MessageServeur =
  | { type: "config"; micro: boolean; agent: boolean; voix: string | null }
  | { type: "transcription"; texte: string; final: boolean }
  | {
      type: "reponse";
      darija: string;
      fr: string;
      nature: string;
      compris_fr: string;
      alerte?: string | null;
      repli?: boolean;
    }
  | ({ type: "outil" } & Outil)
  | ({ type: "verificateur" } & Verdict)
  | ({ type: "latences" } & Latences)
  | { type: "etat"; valeur: Etat }
  | { type: "couper" }
  | { type: "erreur"; message: string };

type Ligne = { qui: "elle" | "sawti"; texte: string; fr?: string; image?: string };

const LIBELLES: Record<Etat, string> = {
  repos: "Prête à appeler",
  connexion: "Connexion…",
  ecoute: "Sawti t'écoute",
  reflechit: "Sawti réfléchit…",
  parle: "Sawti parle",
  fin: "Appel terminé",
};

// Lecture des phrases MP3 l'une après l'autre ; « couper » vide la file tout de suite.
class Lecteur {
  private ctx: AudioContext;
  private file: Promise<void> = Promise.resolve();
  private sources = new Set<AudioBufferSourceNode>();
  private generation = 0;

  constructor(ctx: AudioContext) {
    this.ctx = ctx;
  }

  jouer(donnees: ArrayBuffer) {
    const gen = this.generation;
    const decode = this.ctx.decodeAudioData(donnees.slice(0));
    this.file = this.file.then(async () => {
      const buffer = await decode.catch(() => null);
      if (!buffer || gen !== this.generation) return;
      await new Promise<void>((fin) => {
        const s = this.ctx.createBufferSource();
        s.buffer = buffer;
        s.connect(this.ctx.destination);
        s.onended = () => {
          this.sources.delete(s);
          fin();
        };
        this.sources.add(s);
        s.start();
      });
    });
  }

  couper() {
    this.generation++;
    this.sources.forEach((s) => s.stop());
    this.sources.clear();
    this.file = Promise.resolve();
  }
}

export default function Phone() {
  const [etat, setEtat] = useState<Etat>("repos");
  const [lignes, setLignes] = useState<Ligne[]>([]);
  const [partiel, setPartiel] = useState("");
  const [journal, setJournal] = useState<string[]>([]);
  const [tours, setTours] = useState<TourPanneau[]>([]);
  const derniereElle = useRef<string | undefined>(undefined);
  const [config, setConfig] = useState<{ micro: boolean; agent: boolean } | null>(null);
  const [saisie, setSaisie] = useState("");
  const [erreur, setErreur] = useState<string | null>(null);

  const ws = useRef<WebSocket | null>(null);
  const ctx = useRef<AudioContext | null>(null);
  const lecteur = useRef<Lecteur | null>(null);
  const flux = useRef<MediaStream | null>(null);
  const finConv = useRef<HTMLDivElement | null>(null);
  const choixPhoto = useRef<HTMLInputElement | null>(null);
  const [envoiPhoto, setEnvoiPhoto] = useState(false);
  const [microActif, setMicroActif] = useState(false);
  const [niveau, setNiveau] = useState(0);

  // Accolades : scrollIntoView renvoie une Promise dans les Chromium récents, et React
  // prendrait cette valeur pour une fonction de nettoyage (« destroy is not a function »).
  useEffect(() => {
    finConv.current?.scrollIntoView({ behavior: "smooth" });
  }, [lignes, partiel]);
  useEffect(() => () => raccrocher(), []);

  const noter = (t: string) => setJournal((j) => [...j.slice(-40), t]);

  // Les messages d'un tour arrivent entre « reflechit » et « latences » : on les range dans le dernier tour.
  const majTour = (f: (t: TourPanneau) => TourPanneau) =>
    setTours((ts) => (ts.length === 0 ? ts : [...ts.slice(0, -1), f(ts[ts.length - 1])]));

  function ajouterElle(texte: string) {
    derniereElle.current = texte;
    setLignes((l) => [...l, { qui: "elle", texte }]);
  }

  function recevoir(m: MessageServeur) {
    switch (m.type) {
      case "config":
        setConfig({ micro: m.micro, agent: m.agent });
        if (!m.agent) noter("⚠ agent indisponible (base, Ollama ou secret)");
        if (!m.micro) noter("⚠ modèles ASR/VAD absents : saisie au clavier seulement");
        break;
      case "transcription":
        if (m.final) {
          setPartiel("");
          ajouterElle(m.texte);
        } else setPartiel(m.texte);
        break;
      case "reponse":
        setLignes((l) => [...l, { qui: "sawti", texte: m.darija, fr: m.fr }]);
        majTour((t) => ({
          ...t,
          compris: m.compris_fr,
          nature: m.nature,
          fr: m.fr,
          alerte: m.alerte,
          repli: m.repli,
        }));
        break;
      case "outil":
        majTour((t) => ({ ...t, outils: [...t.outils, { nom: m.nom, duree_ms: m.duree_ms, resume: m.resume }] }));
        break;
      case "verificateur":
        majTour((t) => ({ ...t, verdicts: [...t.verdicts, { accepte: m.accepte, motifs: m.motifs }] }));
        break;
      case "latences":
        majTour((t) => ({ ...t, latences: { etapes: m.etapes, total: m.total } }));
        break;
      case "etat":
        if (m.valeur === "reflechit") {
          const elle = derniereElle.current;
          derniereElle.current = undefined;
          setTours((ts) => [...ts, { n: ts.length + 1, elle, outils: [], verdicts: [] }]);
        }
        setEtat(m.valeur);
        if (m.valeur === "fin") arreterMicro();
        break;
      case "couper":
        lecteur.current?.couper();
        break;
      case "erreur":
        noter(`erreur : ${m.message}`);
        break;
    }
  }

  async function appeler() {
    setErreur(null);
    setLignes([]);
    setJournal([]);
    setTours([]);
    setEtat("connexion");
    const audio = new AudioContext();
    ctx.current = audio;
    lecteur.current = new Lecteur(audio);

    const proto = location.protocol === "https:" ? "wss" : "ws";
    const socket = new WebSocket(`${proto}://${location.host}/ws/call`);
    socket.binaryType = "arraybuffer";
    ws.current = socket;
    socket.onmessage = (e) => {
      if (e.data instanceof ArrayBuffer) lecteur.current?.jouer(e.data);
      else recevoir(JSON.parse(e.data as string) as MessageServeur);
    };
    socket.onclose = () => {
      setEtat("fin");
      arreterMicro();
    };
    socket.onerror = () => setErreur("Connexion impossible à l'API (uvicorn lancé ?)");

    try {
      // Annulation d'écho : sinon le micro entend la voix de Sawti et la coupe.
      const micro = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 },
      });
      flux.current = micro;
      await audio.audioWorklet.addModule("/micro-worklet.js");
      const noeud = new AudioWorkletNode(audio, "micro-pcm");
      let dernierNiveau = 0;
      let trames = 0;
      noeud.port.onmessage = (e: MessageEvent<ArrayBuffer>) => {
        trames++;
        if (socket.readyState === WebSocket.OPEN) socket.send(e.data);
        // Niveau du micro, affiché ~10 fois par seconde : montre qu'il capte bien sa voix.
        const maintenant = performance.now();
        if (maintenant - dernierNiveau > 100) {
          dernierNiveau = maintenant;
          const pcm = new Int16Array(e.data);
          let somme = 0;
          for (const v of pcm) somme += v * v;
          setNiveau(Math.min(1, Math.sqrt(somme / pcm.length) / 3000));
        }
      };
      setMicroActif(true);
      audio.createMediaStreamSource(micro).connect(noeud);
      // Chrome ne fait tourner un nœud audio que s'il mène à la sortie : on le relie à un
      // gain nul (aucun son n'est rejoué), sinon le micro ne transmet rien.
      const muet = audio.createGain();
      muet.gain.value = 0;
      noeud.connect(muet).connect(audio.destination);
      if (audio.state === "suspended") await audio.resume();

      const piste = micro.getAudioTracks()[0];
      noter(`micro : ${piste?.label || "inconnu"} (${piste?.readyState ?? "?"}), audio ${audio.state}`);
      setTimeout(() => {
        if (trames === 0)
          setErreur(
            "Le micro ne transmet aucun son : vérifie le micro choisi (icône dans la barre d'adresse, et Paramètres Windows > Son > Entrée).",
          );
      }, 2500);
    } catch (e) {
      setErreur(`Micro refusé ou absent (${String(e)}) : la saisie au clavier reste possible.`);
    }
  }

  function arreterMicro() {
    flux.current?.getTracks().forEach((t) => t.stop());
    flux.current = null;
    setMicroActif(false);
    setNiveau(0);
  }

  function raccrocher() {
    if (ws.current?.readyState === WebSocket.OPEN) ws.current.send(JSON.stringify({ type: "raccrocher" }));
    ws.current?.close();
    ws.current = null;
    arreterMicro();
    lecteur.current?.couper();
    void ctx.current?.close();
    ctx.current = null;
  }

  function envoyer(message: object) {
    if (ws.current?.readyState === WebSocket.OPEN) ws.current.send(JSON.stringify(message));
  }

  function envoyerTexte() {
    const t = saisie.trim();
    if (!t) return;
    lecteur.current?.couper();
    ajouterElle(t);
    envoyer({ type: "texte", texte: t });
    setSaisie("");
  }

  // Photo d'un courrier : déposée par HTTP (métadonnées retirées côté serveur), puis
  // annoncée sur l'appel. Seul l'identifiant passe par le WebSocket.
  async function envoyerPhoto(fichier: File) {
    setEnvoiPhoto(true);
    try {
      const r = await fetch("/api/documents", {
        method: "POST",
        headers: { "Content-Type": fichier.type || "application/octet-stream" },
        body: fichier,
      });
      const corps = (await r.json()) as { image_id?: string; detail?: string };
      if (!r.ok || !corps.image_id) {
        noter(`photo refusée : ${corps.detail ?? r.status}`);
        return;
      }
      lecteur.current?.couper();
      derniereElle.current = "(photo d'un courrier)";
      setLignes((l) => [...l, { qui: "elle", texte: "", image: URL.createObjectURL(fichier) }]);
      envoyer({ type: "document", image_id: corps.image_id });
    } catch {
      noter("photo : envoi impossible");
    } finally {
      setEnvoiPhoto(false);
    }
  }

  const enAppel = etat !== "repos" && etat !== "fin";

  return (
    <div className="phone-page">
      <section className="phone">
        <header className="phone-etat" data-etat={etat}>
          <span className="voyant" />
          {LIBELLES[etat]}
        </header>

        {enAppel && (
          <div className="micro-etat" dir="ltr">
            {microActif && config?.micro ? (
              <>
                <span>🎙 micro</span>
                <span className="micro-jauge">
                  <span style={{ width: `${Math.round(niveau * 100)}%` }} />
                </span>
                <span className="petit">parle, puis marque une pause</span>
              </>
            ) : (
              <span className="petit">
                {config && !config.micro
                  ? "🎙 reconnaissance vocale indisponible côté serveur : utilise le clavier"
                  : "🎙 micro non autorisé : utilise le clavier"}
              </span>
            )}
          </div>
        )}

        <div className="conversation" dir="rtl">
          {lignes.map((l, i) => (
            <p key={i} className={`bulle ${l.qui}`}>
              {l.image ? <img className="photo" src={l.image} alt="Photo envoyée" /> : l.texte}
            </p>
          ))}
          {partiel && <p className="bulle elle partiel">{partiel}</p>}
          <div ref={finConv} />
        </div>

        {erreur && <p className="erreur">{erreur}</p>}

        <div className="touches">
          {["1", "2", "3", "0"].map((v) => (
            <button key={v} disabled={!enAppel} onClick={() => {
                derniereElle.current = `(touche ${v})`;
                envoyer({ type: "touche", valeur: v });
              }}>
              {v}
            </button>
          ))}
        </div>

        <form
          className="saisie"
          onSubmit={(e) => {
            e.preventDefault();
            envoyerTexte();
          }}
        >
          <input
            dir="auto"
            value={saisie}
            disabled={!enAppel}
            placeholder="Saisie de secours au clavier"
            onChange={(e) => setSaisie(e.target.value)}
          />
          <button type="submit" disabled={!enAppel}>
            Envoyer
          </button>
        </form>

        <input
          ref={choixPhoto}
          type="file"
          accept="image/png,image/jpeg"
          capture="environment"
          hidden
          onChange={(e) => {
            const f = e.target.files?.[0];
            e.target.value = "";
            if (f) void envoyerPhoto(f);
          }}
        />
        <button className="photo-bouton" disabled={!enAppel || envoiPhoto} onClick={() => choixPhoto.current?.click()}>
          {envoiPhoto ? "Envoi…" : "📷 Photo d'un courrier"}
        </button>

        {enAppel ? (
          <button className="raccrocher" onClick={raccrocher}>
            Raccrocher
          </button>
        ) : (
          <button className="appeler" onClick={() => void appeler()}>
            Appeler Sawti
          </button>
        )}
      </section>

      <AgentPanel tours={tours} config={config} journal={journal} />
    </div>
  );
}
