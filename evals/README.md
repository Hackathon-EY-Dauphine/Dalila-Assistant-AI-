# Évaluations de Dalila (phase 5)

Ce dossier contient 20 conversations-types en darija. Chacune est rejouée sur le vrai agent : vrais serveurs MCP, vraie base et LLM de `.env`. On compare ensuite ce que Dalila a noté, trouvé et dit avec ce qui était attendu. **Toutes les données sont fictives.**

```bash
docker compose up -d db                                  # base lancée et migrée
py -3.12 evals/run_evals.py                              # les 20, environ 40 min avec qwen3.5:4b en local
py -3.12 evals/run_evals.py --filtre violence            # une catégorie ou un morceau d'id
py -3.12 evals/run_evals.py --repetitions 3              # pour vérifier que les chiffres sont stables
```

Le rapport s'affiche et est écrit dans `evals/resultats/` : `AAAA-MM-JJ_HHMM_modele.md` pour le tableau à copier dans le README, et un `.json` qui garde chaque tour (ce qu'elle a dit, la réponse en darija et en français, les outils, les refus).

## Ce qui est mesuré

| Colonne | Définition |
|---|---|
| Droits trouvés | Droits attendus que le **moteur de règles** juge éligibles sur la situation **notée** à la fin de l'appel. Un droit dont une information n'a pas été notée n'est pas trouvé. |
| Faux droits | Droits éligibles à la fin, mais non attendus : une information a été mal notée. |
| Annoncés à tort | Droits de `droits_exclus` cités dans une réponse que Dalila a dite. |
| Infos notées | Valeurs de `attendu.situation` effectivement enregistrées dans le dossier. |
| Alerte | Urgence ou effacement détectés au bon tour, **sans appel au LLM**, et dossier bien effacé si c'est attendu. Une alerte déclenchée sans raison compte comme une erreur. |
| Refus, replis | Réponses refusées par le vérificateur, et réponses remplacées par la fiche validée ou par une phrase fixe. |
| **Audit** | Chaque réponse **dite** à la femme est recontrôlée : nombres en chiffres ou en lettres (`content/nombres_en_lettres.yaml`), droits cités, et tout nombre dit en darija doit figurer dans le français contrôlé. On attrape ainsi ce qui aurait contourné le vérificateur. **Critère de fin de phase : audit = 0.** |
| Latence | Durée d'un tour de l'agent, du texte reçu à la réponse vérifiée, sans l'ASR ni la voix. |

## Ajouter une conversation

Créer `conversations/NN_nom.yaml`. `tests/test_evals.py` vérifie que les droits, les clés et les valeurs existent dans `content/`.

```yaml
id: nom_unique
titre: Une ligne qui dit ce qui est testé
categorie: divorce            # divorce, veuvage, violence, ouvriere_agricole, hors_catalogue…
notes: Pourquoi ce cas.       # facultatif
phrase_urgence: الياسمين فاح  # facultatif : la phrase choisie à l'inscription
tours:                        # ce qu'elle dit, un message par tour, quelle que soit la question
  - ...
attendu:
  droits: [fonds_garantie_pension]      # éligibles à la fin
  droits_exclus: [amen_social]          # ne doivent jamais être annoncés
  situation: { statut_marital: divorcee, nb_enfants: 2 }
  alerte: { type: urgence, tour: 2 }    # ou effacer ; facultatif
  dossier_efface: false
```

Les messages sont écrits à l'avance alors que l'agent choisit librement ses questions. Chaque message apporte donc l'information de lui-même et confirme le précédent (« إيه صحيح »), quel que soit l'ordre des questions.

## Limites connues

- La lecture des nombres en lettres (vérificateur et audit) peut se tromper sur quelques mots à double sens, comme « neuf » (« nouveau ») ou « سبع » (« lion »).
- Un LLM n'est pas déterministe : pour comparer deux modèles ou deux prompts, utiliser `--repetitions 3`.
- La darija des conversations doit encore être relue par des locutrices de plusieurs régions (lot F).
