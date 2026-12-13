// Saisie du code à 4 chiffres : gros chiffres, quatre points qui se remplissent, une petite
// vibration à chaque touche. Le code n'est jamais gardé : il part dès le 4e chiffre.
import { useEffect, useState } from "react";
import { EffacerChiffre } from "./Symboles";
import { T } from "./textes";

const vibrer = (ms: number) => {
  if ("vibrate" in navigator) navigator.vibrate(ms);
};

export default function Clavier({
  titre,
  aide,
  erreur,
  occupe,
  surCode,
}: {
  titre: string;
  aide?: string;
  erreur?: string | null;
  occupe?: boolean;
  surCode: (code: string) => void;
}) {
  const [code, setCode] = useState("");

  // Une erreur (code faux) vide la saisie et secoue les points.
  useEffect(() => {
    if (erreur) {
      setCode("");
      vibrer(180);
    }
  }, [erreur]);

  function taper(c: string) {
    if (occupe || code.length >= 4) return;
    vibrer(12);
    const suivant = code + c;
    setCode(suivant);
    if (suivant.length === 4) {
      setTimeout(() => {
        surCode(suivant);
        setCode("");
      }, 150);
    }
  }

  return (
    <div className="clavier-ecran">
      <h2 className="titre-ecran">{titre}</h2>
      {aide && <p className="aide">{aide}</p>}
      <div className={`points${erreur ? " secoue" : ""}`} aria-live="polite" aria-label={`${code.length} / 4`}>
        {[0, 1, 2, 3].map((i) => (
          <span key={i} className={i < code.length ? "plein" : ""} />
        ))}
      </div>
      <p className="message-erreur" role="alert">
        {erreur ?? " "}
      </p>
      <div className="pave" dir="ltr">
        {["1", "2", "3", "4", "5", "6", "7", "8", "9"].map((c) => (
          <button key={c} type="button" onClick={() => taper(c)} disabled={occupe}>
            {c}
          </button>
        ))}
        <span />
        <button type="button" onClick={() => taper("0")} disabled={occupe}>
          0
        </button>
        <button
          type="button"
          className="pave-effacer"
          aria-label={T.effacerChiffre}
          onClick={() => setCode((x) => x.slice(0, -1))}
          disabled={occupe || !code}
        >
          <EffacerChiffre />
        </button>
      </div>
    </div>
  );
}
