# Sawti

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
- [x] Phase 6 : panneau agent (à côté du téléphone) et écran ministère (http://localhost:5173/#ministere, données fictives : `py -3.12 scripts/seed_demo.py`)
