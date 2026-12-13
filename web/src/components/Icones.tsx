// Icônes SVG en ligne (aucune dépendance) : trait 2 px, couleur héritée du texte.
import type { SVGProps } from "react";

type P = SVGProps<SVGSVGElement>;
const base = {
  viewBox: "0 0 24 24",
  fill: "none",
  stroke: "currentColor",
  strokeWidth: 2,
  strokeLinecap: "round",
  strokeLinejoin: "round",
  "aria-hidden": true,
} as const;

export const IconeTelephone = (p: P) => (
  <svg {...base} {...p}>
    <path d="M22 16.9v3a2 2 0 0 1-2.2 2 19.8 19.8 0 0 1-8.6-3.1 19.5 19.5 0 0 1-6-6A19.8 19.8 0 0 1 2.1 4.2 2 2 0 0 1 4.1 2h3a2 2 0 0 1 2 1.7c.1.9.4 1.8.7 2.7a2 2 0 0 1-.5 2.1L8 9.8a16 16 0 0 0 6 6l1.3-1.3a2 2 0 0 1 2.1-.4c.9.3 1.8.6 2.7.7a2 2 0 0 1 1.7 2z" />
  </svg>
);

export const IconeGraphique = (p: P) => (
  <svg {...base} {...p}>
    <path d="M3 3v18h18" />
    <path d="M7 15v3M12 10v8M17 6v12" />
  </svg>
);

export const IconePouls = (p: P) => (
  <svg {...base} {...p}>
    <path d="M22 12h-4l-3 8L9 4l-3 8H2" />
  </svg>
);

export const IconeEnvoyer = (p: P) => (
  <svg {...base} {...p}>
    <path d="M22 2 11 13" />
    <path d="M22 2 15 22l-4-9-9-4 20-7z" />
  </svg>
);

export const IconeAppareil = (p: P) => (
  <svg {...base} {...p}>
    <path d="M23 19a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h4l2-3h6l2 3h4a2 2 0 0 1 2 2z" />
    <circle cx="12" cy="13" r="4" />
  </svg>
);

export const IconeActualiser = (p: P) => (
  <svg {...base} {...p}>
    <path d="M21 12a9 9 0 1 1-3-6.7L21 8" />
    <path d="M21 3v5h-5" />
  </svg>
);

// Logo : une bulle de parole aux couleurs de Dalila, avec trois traits de voix.
export const Logo = (p: P) => (
  <svg viewBox="0 0 40 40" aria-hidden {...p}>
    <defs>
      <linearGradient id="dalila-logo" x1="0" y1="0" x2="1" y2="1">
        <stop offset="0" stopColor="#d9624a" />
        <stop offset="1" stopColor="#a8432c" />
      </linearGradient>
    </defs>
    <path d="M20 3C10.6 3 3 9.7 3 18c0 4.6 2.3 8.7 6 11.4V37l6.6-4.1c1.4.3 2.9.5 4.4.5 9.4 0 17-6.7 17-15S29.4 3 20 3z" fill="url(#dalila-logo)" />
    <g stroke="#fff" strokeWidth="2.6" strokeLinecap="round">
      <path d="M13 15v6" />
      <path d="M20 11v14" />
      <path d="M27 15v6" />
    </g>
  </svg>
);
