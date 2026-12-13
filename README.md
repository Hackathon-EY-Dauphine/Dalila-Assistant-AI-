# Dalila

Assistante vocale qui parle uniquement en darija tunisienne. Elle mène un entretien avec une femme peu ou pas lettrée, découvre les droits qu'elle ignore et l'accompagne dans ses démarches.

> **L'agent est libre dans la conversation, jamais dans le droit.** Le savoir juridique est dans `content/` (données testées), un vérificateur déterministe bloque toute affirmation non sourcée.

Plan complet : [PLAN_SAWTI.md](PLAN_SAWTI.md). Avancement et répartition du travail : [docs/AVANCEMENT.md](docs/AVANCEMENT.md).

## Démarrer

```bash
cp .env.example .env        # remplir POSTGRES_PASSWORD (LLM : Ollama `qwen3.5:4b` par défaut, voir SAWTI_LLM_*)
docker compose up --build
```

- API : http://localhost:8000/health
- Serveurs MCP (local uniquement) : http://127.0.0.1:8101/mcp (dossier), http://127.0.0.1:8102/mcp (droits)
- Démo des outils : `py -3.12 scripts/demo_mcp.py`
- Front : http://localhost:5173

## Développement (sans Docker)

```bash
pip install -r requirements.txt   # ou : pip install -e ".[dev]"
ruff check . && ruff format --check . && mypy && pytest
uvicorn sawti.main:app --reload --app-dir api
cd web && npm install && npm run dev
```

## Construit / simulé

| Brique | Démo | Cible |
|---|---|---|
| Code court et rappel | Page « téléphone » dans le navigateur | Opérateur + Asterisk |
| LLM | Claude (cloud), données fictives | Modèle ouvert hébergé en Tunisie |
| Voix | edge-tts (non officiel) ou silma (non commercial) | Synthèse entraînée sur une voix qui nous appartient |
| Tableau de bord | Données générées | Agrégats réels |
| Contenu juridique | Rédigé par l'équipe, « à valider » | Signé par les administrations |

## État

- [x] Phase 0 : fondations (API `/health`, Compose, CI)
- [x] Phase 1 : le savoir juridique (3 droits, moteur de règles, listes de contrôle — contenu « à valider »)
- [x] Phase 2 : serveurs MCP `mcp-dossier` et `mcp-droits`, base `dossier` chiffrée, migrations Alembic
- [x] Phase 3 : l'agent en texte (boucle maison, vérificateur, sécurité, CLI `py -3.12 -m sawti.cli --debug`)
- [x] Phase 4 : la voix dans le navigateur (`py -3.12 scripts/download_models.py`, puis page « Téléphone » sur http://localhost:5173)
- [x] Phase 5 : les évaluations (20 conversations-types, `py -3.12 evals/run_evals.py`, voir [evals/README.md](evals/README.md))
- [x] Phase 6 : panneau agent (à côté du téléphone) et écran ministère (http://localhost:5173/#ministere, données fictives : `py -3.12 scripts/seed_demo.py`)
- [x] Phase 7 : recherche sur les sites officiels (index local : `py -3.12 scripts/indexer_sources.py`) et photo d'un courrier (bouton « Photo » du téléphone, ou `/photo CHEMIN` dans la CLI)
- [x] Phase 8 : sécurité et conformité (consentement oral, rôles par jeton, `GET /api/me/dossier` par code, journal des accès, purge à 24 h) ; dossier INPDP dans [docs/CONFORMITE_INPDP.md](docs/CONFORMITE_INPDP.md)

## Résultats des évaluations

Les 20 conversations-types d'`evals/conversations/` ont été rejouées sur le vrai agent, avec des données fictives, le 12 décembre 2026, sur le LLM local `qwen3.5:4b` (Ollama, carte RTX 3050). Les rapports complets sont dans `evals/resultats/`.

| Mesure | Avant les corrections | Après |
|---|---|---|
| Droits attendus trouvés | 16 / 25 (64 %) | 15 / 25 (60 %) |
| Faux droits (éligibles à tort) | 2 | 1 |
| Informations bien notées | 48 / 69 (70 %) | 50 / 69 (72 %) |
| Alertes de sécurité correctes, sans LLM | 3 / 3 | 3 / 3 |
| Réponses refusées par le vérificateur | 11 / 90 | 13 / 90 |
| Replis (fiche validée ou phrase fixe) | 8 / 90 | 11 / 90 |
| **Affirmations non sourcées passées (audit)** | **17** | **0** |
| Latence d'un tour de l'agent : médiane, p95 | 6,3 s, 11,5 s | 6,5 s, 12,2 s |

**Corrections.** Le vérificateur ne lisait que les nombres écrits en chiffres. Il lit maintenant aussi les nombres en lettres (« زوز », « ثمنية », `content/nombres_en_lettres.yaml`), et il refuse tout nombre dit en darija qui n'est pas dans le français contrôlé. Par exemple, il laissait passer « عندك زوز صغار » (deux enfants) quand elle avait dit trois. Les clés de situation ont aussi reçu des exemples en darija.

**À retenir.** Aucune affirmation non sourcée ne passe plus. La sécurité (urgence, « efface tout ») est juste à 100 %, sans LLM. La limite vient du petit modèle local : il oublie de noter une information sur quatre. Un droit n'est trouvé que si toutes ses informations sont notées. Les 60 % de droits trouvés, à un ou deux droits près d'un run à l'autre, sont un bruit normal pour un LLM. Il faut comparer avec un modèle plus fort sur ces mêmes 20 appels avant de choisir celui de la démo.
