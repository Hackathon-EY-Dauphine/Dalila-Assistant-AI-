# content/articles/

Articles de loi cités **mot pour mot** par l'outil `chercher_article` (CSP, lois spéciales).
Un fichier YAML par texte, rempli uniquement par un juriste, à partir du texte officiel (JORT).

L'équipe ne recopie **aucun** article de mémoire : tant que ce dossier est vide,
`chercher_article` répond qu'aucun article validé n'est disponible.

Format :

```yaml
texte: Code du statut personnel
source: JORT n° …, version consolidée du …
articles:
  - id: csp_53bis           # unique dans tout le dossier
    reference: Article 53 bis
    texte_fr: "…texte officiel exact…"
    texte_ar: "…النص الرسمي…"
    mots_cles: [pension, نفقة]
    valideur: "Nom du juriste"
    version: 2026-12-12
```
