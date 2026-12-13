// Lecture à voix haute des phrases de l'application (content/appli_voix.yaml), avec la voix
// de Dalila. Un seul lecteur réutilisé : après le premier geste, le navigateur le laisse parler.
export type CleVoix =
  | "accueil"
  | "bouton_parler"
  | "bouton_photo"
  | "bouton_dossier"
  | "bouton_urgence"
  | "photo_conseils"
  | "photo_apercu"
  | "photo_lecture"
  | "photo_en_attente"
  | "photo_refusee"
  | "code_entrer"
  | "code_faux"
  | "code_bloque"
  | "code_choisir"
  | "code_confirmer"
  | "codes_differents"
  | "code_enregistre"
  | "code_oublie"
  | "fin_appel"
  | "fin_appel_garder"
  | "pas_de_dossier"
  | "dossier"
  | "effacer"
  | "efface"
  | "dossier_disparu"
  | "connexion_impossible"
  | "attente_longue"
  | "micro_refuse"
  | "erreur";

class Voix {
  private audio: HTMLAudioElement | null = null;
  private actif = false;
  private surChange = new Set<(cle: CleVoix | null) => void>();
  enCours: CleVoix | null = null;

  /** À appeler pendant un geste (toucher) : sans cela le navigateur refuse le son. */
  activer() {
    if (this.actif) return;
    this.audio = new Audio();
    this.audio.preload = "auto";
    this.audio.onended = () => this.noter(null);
    this.audio.onerror = () => this.noter(null);
    this.actif = true;
  }

  get active() {
    return this.actif;
  }

  dire(cle: CleVoix) {
    if (!this.audio) return;
    this.audio.pause();
    this.audio.src = `/api/appli/voix/${cle}`;
    this.noter(cle);
    void this.audio.play().catch(() => this.noter(null));
  }

  taire() {
    this.audio?.pause();
    this.noter(null);
  }

  ecouter(f: (cle: CleVoix | null) => void) {
    this.surChange.add(f);
    return () => {
      this.surChange.delete(f);
    };
  }

  private noter(cle: CleVoix | null) {
    this.enCours = cle;
    this.surChange.forEach((f) => f(cle));
  }
}

export const voix = new Voix();
