// L'appel de l'application : même WebSocket /ws/call que la page de démo, mêmes modèles.
// Différences : ouverture par ticket (code déjà vérifié) ou premier appel (« appli=1 »), et
// rien n'est gardé une fois l'appel fini (la conversation ne vit qu'en mémoire).
import { useCallback, useEffect, useRef, useState } from "react";
import { Lecteur } from "../audio";
import { voix } from "./voix";

export type EtatAppel = "repos" | "connexion" | "ecoute" | "reflechit" | "parle" | "fin";
export type Micro = "attente" | "actif" | "refuse" | "indisponible";
export type Ligne = { qui: "elle" | "dalila"; texte: string };
export type Probleme = "connexion" | "ticket" | "photo" | null;
// Photo : lue maintenant, ou gardée jusqu'à sa réponse au consentement.
export type EtatDocument = "lecture" | "en_attente" | null;

type Message =
  | { type: "config"; micro: boolean; agent: boolean }
  | { type: "appareil"; id: string }
  | { type: "transcription"; texte: string; final: boolean }
  | { type: "reponse"; darija: string }
  | { type: "etat"; valeur: EtatAppel }
  | { type: "document"; statut: "lecture" | "en_attente" }
  | { type: "consentement"; attendu: boolean }
  | { type: "couper" }
  | { type: "erreur"; message: string };

export type Ouverture = { ticket: string } | { nouveau: true };

export async function deposerPhoto(fichier: Blob): Promise<string | null> {
  try {
    const r = await fetch("/api/documents", {
      method: "POST",
      headers: { "Content-Type": fichier.type || "application/octet-stream" },
      body: fichier,
    });
    if (!r.ok) return null;
    return ((await r.json()) as { image_id?: string }).image_id ?? null;
  } catch {
    return null;
  }
}

export function useAppel(surAppareil: (id: string) => void) {
  const [etat, setEtat] = useState<EtatAppel>("repos");
  const [micro, setMicro] = useState<Micro>("attente");
  const [niveau, setNiveau] = useState(0);
  const [lignes, setLignes] = useState<Ligne[]>([]);
  const [partiel, setPartiel] = useState("");
  const [probleme, setProbleme] = useState<Probleme>(null);
  const [longue, setLongue] = useState(false);
  const [document, setDocument] = useState<EtatDocument>(null);
  const [consentement, setConsentement] = useState(false);
  // Pendant que Dalila lit le consentement, le micro n'envoie rien : sa propre voix, captée par
  // le haut-parleur, ne doit pas être prise pour une réponse (« قول لا » serait compris « non »).
  const micMuet = useRef(false);

  const ws = useRef<WebSocket | null>(null);
  const ctx = useRef<AudioContext | null>(null);
  const ctxMicro = useRef<AudioContext | null>(null);
  const flux = useRef<MediaStream | null>(null);
  const lecteur = useRef<Lecteur | null>(null);
  const photoEnAttente = useRef<string | null>(null);
  const pret = useRef(false);
  const consentementRef = useRef(false);
  const etatRef = useRef<EtatAppel>("repos");
  const surAppareilRef = useRef(surAppareil);
  surAppareilRef.current = surAppareil;

  // Réponse longue (le serveur attend la limite par minute du modèle) : on la rassure.
  useEffect(() => {
    if (etat !== "reflechit") {
      setLongue(false);
      return;
    }
    const id = setTimeout(() => setLongue(true), 8000);
    return () => clearTimeout(id);
  }, [etat]);

  const envoyer = useCallback((m: object) => {
    if (ws.current?.readyState === WebSocket.OPEN) ws.current.send(JSON.stringify(m));
  }, []);

  const arreterMicro = useCallback(() => {
    flux.current?.getTracks().forEach((t) => t.stop());
    flux.current = null;
    setNiveau(0);
    void ctxMicro.current?.close();
    ctxMicro.current = null;
  }, []);

  const raccrocher = useCallback(() => {
    envoyer({ type: "raccrocher" });
    ws.current?.close();
    ws.current = null;
    arreterMicro();
    lecteur.current?.couper();
    void ctx.current?.close();
    ctx.current = null;
    pret.current = false;
    photoEnAttente.current = null;
    setEtat((e) => (e === "repos" ? e : "fin"));
  }, [arreterMicro, envoyer]);

  useEffect(() => () => raccrocher(), [raccrocher]);

  function recevoir(m: Message) {
    switch (m.type) {
      case "config":
        if (!m.micro) setMicro("indisponible");
        consentementRef.current = false;
        break;
      case "appareil":
        surAppareilRef.current(m.id);
        break;
      case "transcription":
        if (m.final) {
          setPartiel("");
          setLignes((l) => [...l, { qui: "elle", texte: m.texte }]);
        } else setPartiel(m.texte);
        break;
      case "reponse":
        setLignes((l) => [...l, { qui: "dalila", texte: m.darija }]);
        setDocument((d) => (d === "lecture" ? null : d));
        break;
      case "consentement":
        consentementRef.current = m.attendu;
        // Envoyé juste après le début de sa lecture : on coupe dès maintenant, jusqu'à « écoute ».
        micMuet.current = m.attendu && etatRef.current === "parle";
        setConsentement(m.attendu);
        break;
      case "document":
        setDocument(m.statut);
        voix.dire(m.statut === "lecture" ? "photo_lecture" : "photo_en_attente");
        break;
      case "etat":
        if (m.valeur === "parle") voix.taire(); // jamais par-dessus Dalila
        micMuet.current = m.valeur === "parle" && consentementRef.current;
        etatRef.current = m.valeur;
        setEtat(m.valeur);
        // Premier « écoute » : la session est ouverte, une photo prise avant peut partir.
        if (m.valeur === "ecoute" && !pret.current) {
          pret.current = true;
          if (photoEnAttente.current) {
            envoyer({ type: "document", image_id: photoEnAttente.current });
            photoEnAttente.current = null;
          }
        }
        if (m.valeur === "fin") arreterMicro();
        break;
      case "couper":
        lecteur.current?.couper();
        break;
      case "erreur":
        break; // détail technique : pas pour elle (la voix de Dalila dit déjà quoi faire)
    }
  }

  async function demarrer(ouverture: Ouverture, imageId?: string) {
    setProbleme(null);
    setLignes([]);
    setPartiel("");
    setMicro("attente");
    setEtat("connexion");
    setDocument(null);
    setConsentement(false);
    pret.current = false;
    photoEnAttente.current = imageId ?? null;

    // Contextes audio créés pendant le geste (avant tout await), sinon le navigateur les bloque.
    const audio = new AudioContext();
    ctx.current = audio;
    lecteur.current = new Lecteur(audio);
    let ctx16: AudioContext | null = null;
    try {
      ctx16 = new AudioContext({ sampleRate: 16000 });
    } catch {
      ctx16 = null;
    }
    ctxMicro.current = ctx16;

    const proto = location.protocol === "https:" ? "wss" : "ws";
    const requete = "ticket" in ouverture ? `ticket=${encodeURIComponent(ouverture.ticket)}` : "appli=1";
    const socket = new WebSocket(`${proto}://${location.host}/ws/call?${requete}`);
    socket.binaryType = "arraybuffer";
    ws.current = socket;
    let ouvert = false;
    socket.onopen = () => {
      ouvert = true;
    };
    socket.onmessage = (e) => {
      if (e.data instanceof ArrayBuffer) lecteur.current?.jouer(e.data);
      else recevoir(JSON.parse(e.data as string) as Message);
    };
    socket.onclose = (e) => {
      if (e.code === 4401) setProbleme("ticket");
      else if (!ouvert) setProbleme("connexion");
      setEtat((x) => (x === "repos" ? x : "fin"));
      arreterMicro();
    };

    try {
      const m = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 },
      });
      flux.current = m;
      let entree: AudioContext = audio;
      let source: MediaStreamAudioSourceNode | null = null;
      if (ctx16) {
        try {
          source = ctx16.createMediaStreamSource(m);
          entree = ctx16;
        } catch {
          void ctx16.close();
          ctxMicro.current = null;
        }
      }
      source ??= audio.createMediaStreamSource(m);
      await entree.resume();
      await entree.audioWorklet.addModule("/micro-worklet.js");
      const noeud = new AudioWorkletNode(entree, "micro-pcm");
      let dernier = 0;
      noeud.port.onmessage = (e: MessageEvent<ArrayBuffer>) => {
        if (socket.readyState === WebSocket.OPEN && !micMuet.current) socket.send(e.data);
        const t = performance.now();
        if (t - dernier > 100) {
          dernier = t;
          const pcm = new Int16Array(e.data);
          let s = 0;
          for (const v of pcm) s += v * v;
          setNiveau(Math.min(1, Math.sqrt(s / pcm.length) / 3000));
        }
      };
      source.connect(noeud);
      const muet = entree.createGain();
      muet.gain.value = 0;
      noeud.connect(muet).connect(entree.destination);
      setMicro((x) => (x === "indisponible" ? x : "actif"));
    } catch {
      setMicro((x) => (x === "indisponible" ? x : "refuse"));
    }
  }

  function touche(valeur: "1" | "2" | "3" | "0") {
    lecteur.current?.couper();
    envoyer({ type: "touche", valeur });
  }

  function texte(t: string) {
    lecteur.current?.couper();
    setLignes((l) => [...l, { qui: "elle", texte: t }]);
    envoyer({ type: "texte", texte: t });
  }

  async function photo(fichier: Blob): Promise<boolean> {
    const id = await deposerPhoto(fichier);
    if (!id) {
      setProbleme("photo");
      return false;
    }
    setProbleme(null);
    lecteur.current?.couper();
    if (pret.current) envoyer({ type: "document", image_id: id });
    else photoEnAttente.current = id;
    return true;
  }

  const reinitialiser = () => {
    setEtat("repos");
    setLignes([]);
    setProbleme(null);
  };

  return {
    etat,
    micro,
    niveau,
    lignes,
    partiel,
    probleme,
    longue,
    document,
    consentement,
    demarrer,
    raccrocher,
    touche,
    texte,
    photo,
    reinitialiser,
  };
}
