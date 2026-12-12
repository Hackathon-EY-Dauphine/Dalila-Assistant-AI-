// Barres horizontales, une seule teinte (magnitude), libellé et valeur toujours écrits.
// Une valeur null est une case masquée (< seuil) : pas de barre, texte explicite.

export type Barre = {
  cle: string;
  libelle: string;
  valeur: number | null;
  retrait?: boolean; // sous-étape (ex. étapes de l'agent)
};

type Props = {
  barres: Barre[];
  unite?: string;
  libelleMasque?: string;
};

export default function Barres({ barres, unite = "", libelleMasque = "masqué (< 5)" }: Props) {
  const max = Math.max(1, ...barres.map((b) => b.valeur ?? 0));
  return (
    <ul className="barres" role="list">
      {barres.map((b) => {
        const texte = b.valeur === null ? libelleMasque : `${b.valeur.toLocaleString("fr-FR")}${unite}`;
        return (
          <li key={b.cle} className={b.retrait ? "retrait" : ""} title={`${b.libelle} : ${texte}`}>
            <span className="barre-libelle">{b.libelle}</span>
            <span className="barre-piste">
              {b.valeur !== null && (
                <span className="barre" style={{ width: `${Math.max(1, (b.valeur / max) * 100)}%` }} />
              )}
            </span>
            <span className={b.valeur === null ? "barre-valeur masque" : "barre-valeur"}>{texte}</span>
          </li>
        );
      })}
    </ul>
  );
}
