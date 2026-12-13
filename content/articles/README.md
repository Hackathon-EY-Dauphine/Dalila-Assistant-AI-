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

## `csp.yaml` : import automatique (DÉMO seulement)

`csp.yaml` est **généré** par `scripts/importer_csp.py` à partir du PDF du texte français
publié par observatoire-enfance.tn (« code du statut personnel_fr.pdf »). Le script recopie
chaque article mot pour mot. Il ne fait que recoller les lignes et retirer les notes de bas de
page et les numéros de page. Il ne l'écrit jamais de mémoire.

- Ce texte est **consolidé jusqu'en 1993 : il n'est pas à jour** (par exemple, l'âge du mariage
  de l'article 5 a changé depuis).
- Chaque article porte `a_valider: true`. `chercher_article` ne le sert que si
  `SAWTI_ARTICLES_NON_VALIDES=true` (démo). Le résultat porte alors `source_non_validee`, et le
  vérificateur exige que Dalila dise « pas encore vérifié » et propose l'aide judiciaire.
- Pour valider un article : un juriste le compare au texte en vigueur (JORT, iort.gov.tn), le
  corrige, remplit `valideur` et retire `a_valider`. Il faut alors le déplacer dans un fichier
  tenu à la main, car `csp.yaml` est écrasé à chaque import.

```bash
py -3.12 -I scripts/importer_csp.py chemin/vers/csp_fr.pdf   # réécrit content/articles/csp.yaml
```
