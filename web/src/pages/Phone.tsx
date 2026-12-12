// Page « téléphone » : un appel à Sawti dans le navigateur (contrat WS /ws/call, AVANCEMENT §5.4).
// Elle entend seulement la darija ; le panneau de droite (français, outils, latences) est pour l'équipe.
import { useEffect, useRef, useState } from "react";

type Etat = "repos" | "connexion" | "ecoute" | "reflechit" | "parle" | "fin";

type MessageServeur =
  | { type: "config"; micro: boolean; agent: boolean; voix: string | null }
  | { type: "transcription"; texte: string; final: boolean }
  | { type: "reponse"; darija: string; fr: string; nature: string; compris_fr: string }
  | { type: "outil"; nom: string; duree_ms: number; resume: string }
  | { type: "verificateur"; accepte: boolean; motifs: string[] }
  | { type: "latences"; etapes: Record<string, number>; total: number }
  | { type: "etat"; valeur: Etat }
  | { type: "couper" }
  | { type: "erreur"; message: string };

type Ligne = { qui: "elle" | "sawti"; texte: string; fr?: string };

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
  const [latences, setLatences] = useState<{ etapes: Record<string, number>; total: number } | null>(null);
  const [config, setConfig] = useState<{ micro: boolean; agent: boolean } | null>(null);
  const [saisie, setSaisie] = useState("");
  const [erreur, setErreur] = useState<string | null>(null);

  const ws = useRef<WebSocket | null>(null);
  const ctx = useRef<AudioContext | null>(null);
  const lecteur = useRef<Lecteur | null>(null);
  const flux = useRef<MediaStream | null>(null);
  const finConv = useRef<HTMLDivElement | null>(null);

  useEffect(() => finConv.current?.scrollIntoView({ behavior: "smooth" }), [lignes, partiel]);
  useEffect(() => () => raccrocher(), []);

  const noter = (t: string) => setJournal((j) => [...j.slice(-40), t]);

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
          setLignes((l) => [...l, { qui: "elle", texte: m.texte }]);
        } else setPartiel(m.texte);
        break;
      case "reponse":
        setLignes((l) => [...l, { qui: "sawti", texte: m.darija, fr: m.fr }]);
        noter(`compris : ${m.compris_fr || "—"} [${m.nature}]`);
        break;
      case "outil":
        noter(`outil ${m.nom} (${m.duree_ms} ms) ${m.resume}`);
        break;
      case "verificateur":
        noter(m.accepte ? "vérificateur : accepté" : `vérificateur : REFUSÉ — ${m.motifs.join(" ; ")}`);
        break;
      case "latences":
        setLatences({ etapes: m.etapes, total: m.total });
        break;
      case "etat":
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
    setLatences(null);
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
      noeud.port.onmessage = (e: MessageEvent<ArrayBuffer>) => {
        if (socket.readyState === WebSocket.OPEN) socket.send(e.data);
      };
      audio.createMediaStreamSource(micro).connect(noeud);
    } catch {
      setErreur("Micro refusé ou absent : la saisie au clavier reste possible.");
    }
  }

  function arreterMicro() {
    flux.current?.getTracks().forEach((t) => t.stop());
    flux.current = null;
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
    setLignes((l) => [...l, { qui: "elle", texte: t }]);
    envoyer({ type: "texte", texte: t });
    setSaisie("");
  }

  const enAppel = etat !== "repos" && etat !== "fin";

  return (
    <div className="phone-page">
      <section className="phone">
        <header className="phone-etat" data-etat={etat}>
          <span className="voyant" />
          {LIBELLES[etat]}
        </header>

        <div className="conversation" dir="rtl">
          {lignes.map((l, i) => (
            <p key={i} className={`bulle ${l.qui}`}>
              {l.texte}
            </p>
          ))}
          {partiel && <p className="bulle elle partiel">{partiel}</p>}
          <div ref={finConv} />
        </div>

        {erreur && <p className="erreur">{erreur}</p>}

        <div className="touches">
          {["1", "2", "3", "0"].map((v) => (
            <button key={v} disabled={!enAppel} onClick={() => envoyer({ type: "touche", valeur: v })}>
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

      <aside className="debug">
        <h2>Panneau de l'équipe</h2>
        <p className="petit">
          Données fictives uniquement. {config && `Micro : ${config.micro ? "oui" : "non"} · Agent : ${config.agent ? "oui" : "non"}`}
        </p>
        <h3>Dernier tour (ms)</h3>
        {latences ? (
          <table>
            <tbody>
              {Object.entries(latences.etapes).map(([k, v]) => (
                <tr key={k}>
                  <td>{k}</td>
                  <td>{v}</td>
                </tr>
              ))}
              <tr className="total">
                <td>total serveur</td>
                <td>{latences.total}</td>
              </tr>
            </tbody>
          </table>
        ) : (
          <p className="petit">—</p>
        )}
        <h3>Français (pour l'équipe)</h3>
        {lignes
          .filter((l) => l.fr)
          .slice(-3)
          .map((l, i) => (
            <p key={i} className="petit">
              {l.fr}
            </p>
          ))}
        <h3>Journal</h3>
        <ul className="journal">
          {journal.map((j, i) => (
            <li key={i}>{j}</li>
          ))}
        </ul>
      </aside>
    </div>
  );
}
