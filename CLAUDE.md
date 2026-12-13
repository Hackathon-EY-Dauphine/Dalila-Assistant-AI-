# CLAUDE.md — Dalila

Le plan complet est dans `PLAN_SAWTI.md`. Ce fichier reprend ses sections 1, 2 et 11.

## Dalila en une phrase et la règle d'or

Dalila est une assistante vocale qui parle uniquement en darija tunisienne. Elle mène un entretien avec une femme peu ou pas lettrée, découvre les droits qu'elle ignore (pension, aide juridique, Amen social…) et l'accompagne dans ses démarches.

**La règle d'or : « l'agent est libre dans la conversation, jamais dans le droit ».**

- Un **agent LLM** mène l'entretien et choisit lui-même la question suivante.
- Il ne connaît **pas** la loi. Il agit à travers des **outils MCP** (moteur de règles, fiches validées, articles du CSP).
- Un **vérificateur déterministe** (du code, pas un LLM) bloque toute réponse qui affirme un montant, une date, un article ou un droit qu'aucun outil n'a renvoyé.
- La **sécurité** (phrase d'urgence, « efface tout ») est détectée par le code **avant** l'appel au LLM.

## Décisions figées

| Sujet | Décision |
|---|---|
| Langage serveur | Python 3.12 (cible Docker ; ≥ 3.12 en local) |
| API | FastAPI + WebSocket, HTTP et appel vocal dans le même processus |
| Agent | Boucle d'agent maison (Messages API, boucle manuelle), pas de framework, pas d'agent hébergé |
| LLM (démo) | Claude via le SDK Python `anthropic`, données **fictives uniquement** (loi 2004-63) |
| LLM (production) | Modèle ouvert avec appel d'outils (vLLM ou Ollama) en Tunisie, même interface `LLM.chat()` |
| Outils | Serveurs MCP en Python (FastMCP) + Pydantic, un serveur par domaine, moindre privilège |
| Règles | YAML versionné + moteur Python, chaque règle a sa source et ses cas de test |
| ASR | `TuniSpeech-AI/whisper-tunisian-dialect` (Whisper large-v2 affiné sur la darija), depuis **huggingface.co**, safetensors, converti localement en CTranslate2 int8 et exécuté par `faster-whisper` (GPU si disponible, sinon CPU) ; phrase entière à la fin (pas de streaming) ; CC-BY-NC-4.0 : démo/recherche seulement. LinTO ar-tn 0.1 (Vosk) reste en repli automatique si Whisper manque (`SAWTI_ASR_BACKEND=linto` pour le forcer) |
| VAD | Silero VAD |
| TTS (démo) | edge-tts, voix `ar-TN-ReemNeural` (non officiel, données fictives seulement) |
| TTS (local) | silma-tts-derja (CC-BY-NC-4.0 : démo/recherche seulement) |
| Base de données | PostgreSQL 16 + SQLAlchemy 2 + Alembic, schémas `dossier` et `stats` séparés |
| Front | Vite + React + TypeScript (`web/`) |
| Qualité | pytest, ruff, mypy, GitHub Actions |
| Livraison | Docker Compose (`api`, `mcp-*`, `db`, `web`) |
| Agent « démarches » | Conservé, en dernière phase |

Ne rien télécharger depuis `huggingpeers.co` (imitation de Hugging Face), même un modèle du même
nom : TuniSpeech se prend uniquement sur `huggingface.co/TuniSpeech-AI/whisper-tunisian-dialect`.

## Règles pour Claude Code

- Travailler une phase à la fois et s'arrêter à la fin de chaque phase.
- Ne jamais mettre de droit, de montant ou de délai dans le code : tout est dans `content/`.
- Les outils MCP ne dépendent pas du LLM ; l'agent ne contient aucune règle juridique.
- Toute nouvelle règle arrive avec ses cas de test.
- Tester chaque outil et le vérificateur sans LLM.
- Ne jamais committer `.env`, de clés, ni de données réelles.
- Ne télécharger des modèles que depuis `huggingface.co` ou les dépôts officiels.
- Pour l'API Claude : SDK Python `anthropic` officiel, noms de paramètres vérifiés dans la documentation, pas d'adaptateur « compatible OpenAI ».
- Écrire le code et les commentaires en anglais ou en français, mais les messages destinés aux femmes en darija, en graphie arabe, avec le glossaire.

## Environnement local

- **Pas de venv** : les paquets Python sont installés dans le Python 3.12 global (`C:\Users\ismai\AppData\Local\Programs\Python\Python312`, c'est le `pip` de PowerShell). Ne pas en créer.
- Dans PowerShell, `python` peut tomber sur le raccourci Microsoft Store et Git Bash sur Anaconda (3.13, sans les dépendances) : appeler ce Python 3.12 par son chemin complet, ou `py -3.12`.
- Le paquet `sawti` vit dans `api/sawti/` ; pytest et mypy ont `api/` dans leur chemin.

## Commandes

```bash
pip install -e ".[dev,whisper,whisper-gpu]"   # dépendances Python (sans venv), ASR Whisper + GPU NVIDIA
py -3.12 scripts/download_models.py     # LinTO, Silero VAD et Whisper tunisien (huggingface.co)
ruff check . && ruff format --check .   # lint
mypy                                    # typage
pytest                                  # tests
uvicorn sawti.main:app --reload --app-dir api   # API locale sur :8000
cd web && npm install && npm run dev    # front sur :5173 ; appli des femmes sur :5173/appli/
docker compose up --build               # tout (db, migrate, api, mcp-dossier, mcp-droits, mcp-recherche, mcp-documents, web)
py -3.12 scripts/demo_mcp.py            # appelle chaque outil MCP par HTTP
py -3.12 -m sawti.cli --debug          # parler à Dalila au clavier (Ollama + base lancés)
py -3.12 -m sawti.cli --debug --script scripts/scenario_reference.txt
py -3.12 evals/run_evals.py             # rejoue les 20 conversations-types (base + LLM lancés)
py -3.12 scripts/seed_demo.py --effacer  # statistiques FICTIVES pour l'écran ministère
py -3.12 scripts/indexer_sources.py      # index local des sites officiels (data/index_sources.json)
py -3.12 -I scripts/importer_csp.py <csp_fr.pdf>  # essai : rapport et différences dans data/imports/
py -3.12 -I scripts/importer_csp.py <csp_fr.pdf> --appliquer  # fusion prudente dans content/articles/
# dans la CLI : /photo content/documents/exemples/jugement_fictif.png   /code 1234
py -3.12 -m sawti.dossier.purge          # purge à la main (l'API la lance toutes les heures)
alembic -c api/alembic.ini revision --autogenerate -m "..."   # nouvelle migration
```

## Repères techniques

- SDK MCP **2.x** : `FastMCP` s'appelle `MCPServer` (`mcp.server.mcpserver`). Un refus prévu se
  signale par `ToolError` (via `Refus` + `refus_en_erreur_outil`), sinon le message est masqué.
- `session_id` est injecté par la boucle d'agent, jamais choisi par le LLM.
- LLM : interface `LLM` (`api/sawti/agent/llm/`), backend `compatible` (Ollama `qwen3.5:4b` par défaut,
  réflexion coupée). `ClaudeLLM` pas encore écrit. Les tests de la boucle utilisent un faux LLM.
- Dans un tour, les outils d'écriture passent avant les lectures (sinon chercher_droits lit une
  situation périmée).
- Statistiques : événements anonymes écrits par la passerelle voix (`StatsAppel`), jamais par la
  boucle d'agent ; agrégats masqués (< 5, plus masquage secondaire) dans `api/sawti/stats/`.
- `mcp-droits` n'a ni base ni secret : la situation lui est passée par la boucle d'agent.
- Articles `a_valider` (CSP importé, 1993, non relu) : servis par `chercher_article` seulement si
  `SAWTI_ARTICLES_NON_VALIDES=true`. Le résultat porte alors `source_non_validee` et le vérificateur exige la prudence.
  `statut_validation` (a_valider, en_verification, valide, obsolete) : « valide » exige `a_valider: false`,
  un juriste nommé et `derniere_verification` ; un article `obsolete` n'est jamais servi.
- Importeur : jamais de réparation silencieuse (page arabe en ordre douteux, OCR en échec ->
  erreur fatale) ; jamais d'écrasement d'un article validé ; notes de bas de page gardées à part.
  Failles d'accès connues : `docs/SECURITE.md`.
- Vérificateur : un article cité (« article N », « الفصل N ») doit avoir été renvoyé dans la session ;
  ses nombres ne prouvent que les phrases qui le citent ; la prudence le suit aux tours suivants.
- `mcp-recherche` ne fait aucun appel réseau à la question (index local) ; `mcp-documents` ne renvoie
  que le type (liste fermée) et les dates lus par la vision, `image_id` est injecté comme `session_id`.
- Rôles du personnel : jeton par rôle (`api/sawti/acces.py`) ; aucun n'ouvre un dossier (seul
  numéro + code, `GET /api/me/dossier`). L'écran ministère lit sous le rôle SQL `sawti_stats_lecture`.
  Toute nouvelle route HTTP doit être classée dans `tests/test_safety.py` (ROUTES_PERSONNEL ou ouvertes).
- Appli des femmes (`web/appli/`, `web/src/appli/`) : PWA en darija, mots dans `textes.ts`.
  Phrases lues à voix haute : liste fermée `content/appli_voix.yaml` (`GET /api/appli/voix/<clé>`,
  même voix que Dalila, préparées au démarrage). Photo envoyée avant le consentement : gardée de
  côté, lue après « oui », effacée après « non » ou à la fin de l'appel.
  Connexion = identifiant d'appareil + code à 4 chiffres (`api/sawti/appli.py`, docs/SECURITE.md §1).
- Consentement oral : géré par la passerelle voix (`voice/services.py`), sans LLM, après le
  contrôle de sécurité ; la CLI ne le demande pas.
- Les tests de base utilisent `sawti_test` (dérivée de `DATABASE_URL`) ; sans base ils sont
  ignorés en local, obligatoires en CI (`SAWTI_REQUIRE_DB=1`).
