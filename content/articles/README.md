# content/articles/

Articles de loi cités **mot pour mot** par l'outil `chercher_article` (CSP, lois spéciales).
Un fichier YAML par texte, rempli uniquement par un juriste, à partir du texte officiel (JORT).

L'équipe ne recopie **aucun** article de mémoire. Hors mode démo, `chercher_article` ne sert
que les articles validés ; aujourd'hui il n'y en a aucun.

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

## Champs d'un article

Obligatoires : `id`, `reference`, `texte_fr` ou `texte_ar`, `valideur`, `version`. Tous les
autres sont facultatifs : un ancien fichier reste valide.

| Champ | Sens |
|---|---|
| `texte_ar` | texte arabe **tel que publié** (JORT). Jamais une traduction automatique. |
| `texte_fr` | version française telle que publiée ; ne fait pas foi à la place de l'arabe. |
| `statut_validation` | `a_valider` → `en_verification` → `valide`, ou `obsolete` (abrogé, preuve à l'appui). |
| `numero`, `chapitre`, `section`, `pages` | repères dans le document source. |
| `notes` | notes de bas de page recopiées (texte, page, appel). Une note n'est **pas** un amendement. |
| `amendements` | modifications, recopiées de la source par le juriste (texte, date, source, nature). |
| `expressions` | façons de dire (darija, arabe) pour la recherche ; jamais citées comme loi. |
| `ocr` | texte lu par OCR : à comparer au document avant toute validation. |
| `derniere_verification` | date de la dernière relecture par le juriste. |

Au niveau du texte : `id`, `publication`, `a_jour_au` (dernière modification incluse dans la
version consolidée), `officiel`, `langue_faisant_foi` (à renseigner par le juriste), `notes`
(non rattachées à un article) et `imports` (fichier, sha256, date, langue, pages OCR, outil).

## Valider un article (juriste)

1. Comparer `texte_ar` / `texte_fr` au texte en vigueur (JORT, iort.gov.tn), lire ses `notes`.
2. Corriger si besoin, renseigner `amendements`.
3. Mettre `statut_validation: valide`, `a_valider: false`, `valideur: <nom>`,
   `derniere_verification: <date>`. Le chargement refuse « valide » sans ces trois champs.
4. Un article abrogé passe à `obsolete` (il n'est plus jamais servi), avec la loi qui l'abroge
   dans `amendements`.

Un nouvel import n'écrase **jamais** un article `valide`, `en_verification` ou `obsolete` : la
différence est signalée dans le rapport.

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
- Les notes de bas de page sont gardées dans `notes` (24 dans ce PDF, dont 19 rattachées à leur
  article par l'appel « (1) » ou « * »). Deux notes étaient collées par erreur dans les articles
  119 et 206 par le premier import ; les textes fautifs sont gardés dans
  `historique/csp.yaml` avec le motif.
- Pas de texte arabe : il manque le CSP arabe en vigueur, publié au JORT.

## Importer un texte

```bash
# Essai (par défaut) : rien dans content/ ; candidat, rapport et différences dans data/imports/
py -3.12 -I scripts/importer_csp.py chemin/vers/csp_fr.pdf
# Écrire dans content/ (fusion prudente, voir ci-dessous)
py -3.12 -I scripts/importer_csp.py chemin/vers/csp_fr.pdf --appliquer
# Un autre texte, en arabe, avec OCR des pages scannées
py -3.12 -I scripts/importer_csp.py loi.pdf --langue ar --ocr --texte-id loi_2017_58 \
    --titre "<titre exact>" --source "<JORT n°…, fichier…>" --a-jour-au AAAA-MM-JJ
```

- **Erreurs fatales** (rien n'est écrit) : PDF sans texte ou majoritairement scanné sans `--ocr`,
  page illisible, page arabe dont l'ordre de lecture est douteux, OCR en échec, aucun article,
  version différente de celle du fichier existant.
- **Arabe** : les glyphes de présentation sont ramenés aux lettres de base et les marques bidi
  retirées. pypdf rend souvent les lignes arabes qui mêlent chiffres et texte en ordre *visuel*
  (« … الإعلام2 الفصل ») : ces pages sont refusées, jamais réparées. Il faut une autre source
  ou l'OCR (les pages vectorielles demandent `pip install pypdfium2` pour être rendues).
- **OCR** : Tesseract local (`ara`, `fra` ; chemin dans `SAWTI_TESSERACT` si besoin), seulement
  sur les pages sans texte exploitable. Les articles lus par OCR portent `ocr: true`.
- **Fusion** (`--appliquer`) : articles nouveaux ajoutés ; texte d'une langue manquante complété
  (même version seulement) ; texte non relu qui change remplacé, l'ancien archivé dans
  `historique/` ; article validé jamais écrasé ; article absent du nouvel import gardé.
- **Doublons** : le même fichier (sha256) est signalé ; un numéro vu deux fois garde la
  première occurrence et, si les textes diffèrent, l'article est « à revoir ».
- Les PDF de `tests/fixtures/importer/` sont synthétiques : ils testent le code, pas la qualité
  d'extraction d'un vrai Journal officiel.
