// Symboles de l'application : un seul style (trait 2,2, bouts arrondis), dessinés pour être
// reconnus sans savoir lire. Chaque symbole est toujours accompagné d'un mot en darija.
import type { SVGProps } from "react";

type P = SVGProps<SVGSVGElement>;
const base = {
  viewBox: "0 0 24 24",
  fill: "none",
  stroke: "currentColor",
  strokeWidth: 2.2,
  strokeLinecap: "round",
  strokeLinejoin: "round",
  "aria-hidden": true,
} as const;

export const Combine = (p: P) => (
  <svg {...base} {...p}>
    <path d="M5.5 3.5h3l1.6 4.2-2.1 1.4a11 11 0 0 0 6.9 6.9l1.4-2.1 4.2 1.6v3a2 2 0 0 1-2.2 2A17 17 0 0 1 3.5 5.7a2 2 0 0 1 2-2.2z" />
  </svg>
);

export const Raccroche = (p: P) => (
  <svg {...base} {...p}>
    <path d="M3.2 14.6c-.6-.6-.6-1.6.1-2.2a13 13 0 0 1 17.4 0c.7.6.7 1.6.1 2.2l-1.6 1.6a1.4 1.4 0 0 1-1.8.1l-2.1-1.6a1.4 1.4 0 0 1-.5-1.3l.2-1.6a10 10 0 0 0-6 0l.2 1.6a1.4 1.4 0 0 1-.5 1.3l-2.1 1.6a1.4 1.4 0 0 1-1.8-.1z" />
  </svg>
);

export const Appareil = (p: P) => (
  <svg {...base} {...p}>
    <path d="M3 8.5A2 2 0 0 1 5 6.5h2.3l1.5-2.2h6.4l1.5 2.2H19a2 2 0 0 1 2 2V18a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z" />
    <circle cx="12" cy="13" r="3.6" />
  </svg>
);

export const Feuille = (p: P) => (
  <svg {...base} {...p}>
    <path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z" />
    <path d="M14 3v5h5M9 13h6M9 17h4" />
  </svg>
);

export const Dossier = (p: P) => (
  <svg {...base} {...p}>
    <path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z" />
    <rect x="9.5" y="12" width="5" height="4" rx="1" />
    <path d="M10.5 12v-1a1.5 1.5 0 0 1 3 0v1" />
  </svg>
);

export const Bouee = (p: P) => (
  <svg {...base} {...p}>
    <circle cx="12" cy="12" r="9" />
    <circle cx="12" cy="12" r="4" />
    <path d="m5.6 5.6 3.6 3.6M14.8 14.8l3.6 3.6M18.4 5.6l-3.6 3.6M9.2 14.8l-3.6 3.6" />
  </svg>
);

export const Oui = (p: P) => (
  <svg {...base} {...p}>
    <path d="m5 12.5 4.5 4.5L19 7.5" />
  </svg>
);

export const Non = (p: P) => (
  <svg {...base} {...p}>
    <path d="M6.5 6.5l11 11M17.5 6.5l-11 11" />
  </svg>
);

export const Repeter = (p: P) => (
  <svg {...base} {...p}>
    <path d="M4 12a8 8 0 0 1 13.7-5.6L20 8.5" />
    <path d="M20 4v4.5h-4.5" />
    <path d="M20 12a8 8 0 0 1-13.7 5.6L4 15.5" />
    <path d="M4 20v-4.5h4.5" />
  </svg>
);

export const Personne = (p: P) => (
  <svg {...base} {...p}>
    <circle cx="12" cy="8" r="3.6" />
    <path d="M5 20a7 7 0 0 1 14 0" />
  </svg>
);

export const Oreille = (p: P) => (
  <svg {...base} {...p}>
    <path d="M7 9a5 5 0 0 1 10 0c0 2.6-1.6 3.6-2.6 4.6-.9.9-1 1.7-1.2 2.9A3 3 0 0 1 10.3 19" />
    <path d="M10 9.2a2 2 0 0 1 4 0c0 1-.8 1.5-1.4 2" />
  </svg>
);

export const Ondes = (p: P) => (
  <svg {...base} {...p}>
    <path d="M4 10v4M8 7v10M12 4v16M16 7v10M20 10v4" />
  </svg>
);

export const Oeil = (p: P) => (
  <svg {...base} {...p}>
    <path d="M2.5 12s3.5-6.5 9.5-6.5S21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12z" />
    <circle cx="12" cy="12" r="2.8" />
  </svg>
);

export const Clavier = (p: P) => (
  <svg {...base} {...p}>
    <rect x="2.5" y="6" width="19" height="12" rx="2" />
    <path d="M6.5 10h.01M10 10h.01M14 10h.01M17.5 10h.01M8 14h8" />
  </svg>
);

export const Envoyer = (p: P) => (
  <svg {...base} {...p}>
    <path d="M20 12H5M11 6l-6 6 6 6" />
  </svg>
);

export const Retour = (p: P) => (
  // Écriture de droite à gauche : « revenir » pointe vers la droite.
  <svg {...base} {...p}>
    <path d="M5 12h14M13 6l6 6-6 6" />
  </svg>
);

export const Fermer = Non;

export const Info = (p: P) => (
  <svg {...base} {...p}>
    <circle cx="12" cy="12" r="9" />
    <path d="M12 11v5.5M12 7.6v.01" />
  </svg>
);

export const Effacer = (p: P) => (
  <svg {...base} {...p}>
    <path d="M4 7h16M9.5 7V4.5h5V7M6.5 7l1 12.5a1.5 1.5 0 0 0 1.5 1.5h6a1.5 1.5 0 0 0 1.5-1.5L17.5 7" />
  </svg>
);

export const EffacerChiffre = (p: P) => (
  // Effacer un chiffre : comme sur le clavier du téléphone (pavé de chiffres de gauche à droite).
  <svg {...base} {...p}>
    <path d="M9 5h9.5A2.5 2.5 0 0 1 21 7.5v9a2.5 2.5 0 0 1-2.5 2.5H9l-6-7z" />
    <path d="m11 9.5 5 5M16 9.5l-5 5" />
  </svg>
);

export const Cadenas = (p: P) => (
  <svg {...base} {...p}>
    <rect x="4.5" y="10.5" width="15" height="10" rx="2" />
    <path d="M8 10.5V7.5a4 4 0 0 1 8 0v3" />
    <path d="M12 14.5v2" />
  </svg>
);

export const Calendrier = (p: P) => (
  <svg {...base} {...p}>
    <rect x="3.5" y="5" width="17" height="15.5" rx="2" />
    <path d="M3.5 10h17M8 3v4M16 3v4" />
  </svg>
);

export const Balance = (p: P) => (
  <svg {...base} {...p}>
    <path d="M12 3.5v17M7 20.5h10M5 7.5h14" />
    <path d="M5 7.5 2.5 13a3 3 0 0 0 5 0zM19 7.5 16.5 13a3 3 0 0 0 5 0z" />
  </svg>
);

export const Plus = (p: P) => (
  <svg {...base} {...p}>
    <path d="M12 5v14M5 12h14" />
  </svg>
);

// Motif de la bande du haut : étoile à huit branches (khatem), répétée très légèrement.
export const Motif = () => (
  <svg className="motif" aria-hidden width="100%" height="100%">
    <defs>
      <pattern id="khatem" width="36" height="36" patternUnits="userSpaceOnUse">
        <g fill="none" stroke="currentColor" strokeWidth="1">
          <rect x="10" y="10" width="16" height="16" />
          <rect x="10" y="10" width="16" height="16" transform="rotate(45 18 18)" />
        </g>
      </pattern>
    </defs>
    <rect width="100%" height="100%" fill="url(#khatem)" />
  </svg>
);

export const HautParleur = (p: P) => (
  <svg {...base} {...p}>
    <path d="M4 9.5v5h3.5L12 19V5L7.5 9.5z" />
    <path d="M15.5 9a4 4 0 0 1 0 6M18.3 6.3a8 8 0 0 1 0 11.4" />
  </svg>
);

export const Soleil = (p: P) => (
  <svg {...base} {...p}>
    <circle cx="12" cy="12" r="4" />
    <path d="M12 2.5v2M12 19.5v2M2.5 12h2M19.5 12h2M5.3 5.3l1.4 1.4M17.3 17.3l1.4 1.4M5.3 18.7l1.4-1.4M17.3 6.7l1.4-1.4" />
  </svg>
);

export const Cadre = (p: P) => (
  <svg {...base} {...p}>
    <path d="M3 8V5a2 2 0 0 1 2-2h3M16 3h3a2 2 0 0 1 2 2v3M21 16v3a2 2 0 0 1-2 2h-3M8 21H5a2 2 0 0 1-2-2v-3" />
    <path d="M9 8h6M9 12h6M9 16h4" />
  </svg>
);

export const Main = (p: P) => (
  <svg {...base} {...p}>
    <path d="M8 13V5.5a1.5 1.5 0 0 1 3 0V11M11 10.5V4a1.5 1.5 0 0 1 3 0v6.5M14 10.5V5.5a1.5 1.5 0 0 1 3 0V14" />
    <path d="M17 9.5a1.5 1.5 0 0 1 3 0V15a6 6 0 0 1-6 6h-1.6a6 6 0 0 1-4.6-2.2L4.6 15a1.5 1.5 0 0 1 2.3-2L8 14" />
  </svg>
);

// Illustration du bon geste : une feuille bien cadrée, sous la lumière.
export const IllustrationPhoto = () => (
  <svg viewBox="0 0 220 150" className="illustration" aria-hidden>
    <rect x="10" y="112" width="200" height="12" rx="6" fill="#ede5d6" />
    <g transform="rotate(-4 110 70)">
      <rect x="62" y="28" width="96" height="84" rx="4" fill="#fffdf9" stroke="#1d1b18" strokeWidth="2" />
      <path d="M76 46h68M76 58h68M76 70h52M76 82h60M76 94h36" stroke="#b8ad99" strokeWidth="4" strokeLinecap="round" />
    </g>
    <g fill="none" stroke="#1f4a3f" strokeWidth="3.5" strokeLinecap="round">
      <path d="M50 20v-8h12M170 20v-8h-12M50 120v8h12M170 120v8h-12" />
    </g>
    <g stroke="#c98a1c" strokeWidth="3" strokeLinecap="round">
      <circle cx="196" cy="20" r="8" fill="#f7ebd2" />
      <path d="M196 4v-2M212 20h2M207 9l2-2M207 31l2 2M185 9l-2-2" />
    </g>
  </svg>
);
