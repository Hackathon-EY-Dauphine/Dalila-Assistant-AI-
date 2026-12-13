# Dalila : architecture finale et plan d'exécution

> Document de référence à donner à Claude Code pour construire Dalila.
> Version du 12 décembre 2026. Il se base sur le dossier Dalila, sur le document « Dalila : architecture technique (cible et MVP 48 h) » et sur les décisions prises depuis. La contrainte des 48 h ne s'applique plus : ce plan va du dépôt vide au pilote.

---

## 0. Comment utiliser ce fichier avec Claude Code

1. Crée un dépôt vide `sawti/`, copie ce fichier à la racine sous le nom `PLAN_SAWTI.md`, puis lance Claude Code dans ce dossier.
2. Premier message à Claude Code :
   > « Lis PLAN_SAWTI.md en entier. Crée CLAUDE.md à partir des sections 1, 2 et 11. Puis exécute la phase 0, et arrête-toi à la fin de chaque phase pour que je valide. »
3. Travaille **une phase à la fois**. Chaque phase a ses critères de fin : ne passe pas à la suivante tant qu'ils ne sont pas tous verts.
4. Avant la phase 2, prépare les clés de la section 5 (une seule est obligatoire).

---

## 1. Dalila en une phrase et la règle d'or

Dalila est une assistante vocale qui parle uniquement en darija tunisienne. Elle mène un entretien avec une femme peu ou pas lettrée, découvre les droits qu'elle ignore (pension, aide juridique, Amen social…) et l'accompagne dans ses démarches.

**La règle d'or de l'architecture : « l'agent est libre dans la conversation, jamais dans le droit ».**

- Un **agent LLM** mène l'entretien et choisit lui-même la question suivante.
- Il ne connaît **pas** la loi. Il agit à travers des **outils MCP** (moteur de règles, fiches validées, articles du CSP).
- Un **vérificateur déterministe** (du code, pas un LLM) bloque toute réponse qui affirme un montant, une date, un article ou un droit qu'aucun outil n'a renvoyé.
- La **sécurité** (phrase d'urgence, « efface tout ») est détectée par le code **avant** l'appel au LLM.

---

## 2. Décisions figées

| Sujet | Décision | Remarque |
|---|---|---|
| Langage serveur | Python 3.12 | Vosk, SDK MCP et audio sont en Python |
| API | FastAPI + WebSocket | HTTP et appel vocal dans le même processus |
| Agent | Boucle d'agent maison (Messages API, boucle manuelle) | ~150 lignes, explicable ligne par ligne au jury. Pas de framework, pas d'agent hébergé : en production tout doit tourner chez le client en Tunisie |
| LLM (démo) | Claude via l'API Anthropic, SDK Python `anthropic` | Données **fictives uniquement** (loi 2004-63) |
| LLM (production) | Modèle ouvert avec appel d'outils, servi par vLLM ou Ollama sur GPU hébergé en Tunisie | Même interface `LLM.chat()`, aucun autre code ne change |
| Outils | Serveurs MCP en Python (FastMCP) + Pydantic | Un serveur par domaine, moindre privilège |
| Règles | YAML versionné + moteur Python | Chaque règle a sa source et ses cas de test |
| ASR (écoute) | **LinTO ASR ar-tn 0.1** (Linagora, Kaldi, Apache 2.0) via **Vosk**, CPU, streaming | Whisper est écarté (79,7 % de WER sur la darija sans adaptation, lent sans GPU) |
| VAD | Silero VAD | Détecte la fin de parole et l'interruption |
| TTS (démo) | **edge-tts**, voix **ar-TN-ReemNeural** | Gratuit, sans clé, **non officiel** : peut casser sans prévenir, et le texte part chez Microsoft. Démo sur données fictives seulement |
| TTS (alternative locale) | **silma-tts-derja** (F5-TTS) | Tourne en local. Licence **non commerciale** (CC-BY-NC-4.0) : démo et recherche seulement |
| TTS (production) | Voix de synthèse entraînée sur une voix enregistrée dont l'équipe possède les droits | Pas d'enregistrements humains pour l'instant |
| Base de données | PostgreSQL 16 + SQLAlchemy 2 + Alembic | Schémas `dossier` et `stats` séparés dès le départ |
| Front | Vite + React + TypeScript | Page « téléphone », panneau agent, écran ministère |
| Qualité | pytest, ruff, mypy, GitHub Actions | Tests verts visibles |
| Livraison | Docker Compose (`api`, `mcp-*`, `db`, `web`) | `docker compose up` lance tout |
| Agent « démarches » hors appel | **Conservé, mais en dernière phase** | Peut être retiré plus tard sans toucher au reste |

**Lien écarté.** Un lien « TuniSpeech whisper » reçu pendant le projet pointait vers un domaine qui imite Hugging Face (`huggingpeers.co`). Ne rien télécharger depuis ce domaine. Les modèles viennent uniquement de `huggingface.co` ou des dépôts officiels.

---

## 3. Architecture finale

### 3.1 Vue d'ensemble

```
   Téléphone (cible)        Navigateur (MVP)          Appli / WhatsApp (plus tard)
   code court + rappel      page « téléphone »        message vocal
   Asterisk + opérateur     WebSocket                 adaptateur
            \___________________|_______________________/
                                |
                     PASSERELLE VOIX  (VAD Silero, coupure si elle parle)
                                |
                        ASR  LinTO ar-tn 0.1 (Vosk, streaming)
                                |
                  CONTRÔLE DE SÉCURITÉ (code, avant le LLM)
                  phrase d'urgence -> outil urgence()   « efface tout » -> suppression
                                |
             ORCHESTRATEUR  = agent d'entretien (LLM, ≤ 2 appels d'outils / tour)
               |            |               |                    |
     mcp-dossier       délègue à :     délègue à :          délègue à :
     (situation,       SOUS-AGENT      SOUS-AGENT           AGENT DÉMARCHES
      rappels,         JURIDIQUE       DOCUMENTS            (hors appel,
      urgence,         mcp-droits      mcp-documents        dernière phase)
      humain)          mcp-recherche   (OCR)                mcp-droits, mcp-dossier
                                |
                   VÉRIFICATEUR (code déterministe, < 20 ms)
                   refus -> l'agent refait 1 fois -> sinon lecture de la fiche
                                |
                    TTS  edge-tts ar-TN-ReemNeural (démo) | silma (local)
                                |
                          retour audio vers la porte

   Dossier (PostgreSQL, chiffré)      Statistiques anonymes (schéma stats)      Catalogue (Git)
   serveur uniquement                 seul accès du ministère                   juristes seulement
```

### 3.2 Le déroulé d'un tour (budget visé : 2 à 3 s)

| Étape | Budget | Comment |
|---|---|---|
| Fin de parole + texte final ASR | 0,7 à 0,9 s | LinTO décode pendant qu'elle parle, VAD ≈ 0,6 s de silence |
| Contrôle de sécurité | < 5 ms | Comparaison d'empreinte normalisée, avant tout LLM |
| Agent : réflexion + 1 à 2 appels d'outils | 0,8 à 1,5 s | Outils locaux en millisecondes, 2 appels au plus |
| Vérificateur | < 20 ms | Code pur |
| Début de la voix | 0,3 à 0,6 s | Synthèse de la première phrase seulement |
| **Total** | **≈ 2 à 3 s** | Au-delà de 1,5 s d'attente, un clip « nchouf… » part tout de suite |

Chaque étape est chronométrée et affichée dans le panneau de débogage. Ces chiffres sont des objectifs à mesurer, pas des promesses.

### 3.3 Les agents

| Agent | Rôle | Modèle (démo) | Serveurs MCP | Quand |
|---|---|---|---|---|
| **Orchestrateur** (entretien) | Parler en darija, choisir la question, faire confirmer, déléguer | Voir 3.4 | `mcp-dossier` + outils de délégation | Chaque tour, temps réel |
| **Sous-agent juridique** | Croiser la situation avec règles, fiches, articles. Dire quels droits, pourquoi, et ce qui manque | Voir 3.4 | `mcp-droits`, `mcp-recherche` | En parallèle, pendant que l'orchestrateur fait confirmer |
| **Sous-agent documents** | Lire un courrier photographié : type, dates, urgence | Voir 3.4 (vision) | `mcp-documents` | Quand elle envoie une photo |
| **Agent démarches** (dernière phase) | Préparer pièces, bureau, délais, rappels | Voir 3.4 | `mcp-droits`, `mcp-dossier` | Après l'appel, en tâche de fond |

Pour l'orchestrateur, déléguer est un outil comme un autre (`deleguer_juridique(situation)`). Un sous-agent ne renvoie qu'un résumé court et structuré, par exemple `{"fonds_garantie": "eligible", "manque": ["revenus"]}`. Les textes longs (articles, pages web, OCR) restent dans son propre contexte.

### 3.4 Le LLM derrière une interface

```python
class LLM(Protocol):
    async def chat(self, system: str, messages: list, tools: list) -> LLMResponse: ...
```

Deux implémentations : `ClaudeLLM` (démo) et `LocalLLM` (vLLM ou Ollama, production).

Réglages pour `ClaudeLLM`, tous en variables d'environnement :

| Variable | Valeur par défaut | Rôle |
|---|---|---|
| `SAWTI_MODEL_ORCHESTRATEUR` | `claude-opus-5-5` | Agent d'entretien |
| `SAWTI_EFFORT_ORCHESTRATEUR` | `low` | Réponses courtes et rapides |
| `SAWTI_MODEL_JURIDIQUE` | `claude-opus-5-5` | Raisonnement juridique |
| `SAWTI_EFFORT_JURIDIQUE` | `medium` | |
| `SAWTI_MODEL_DOCUMENTS` | `claude-opus-5-5` | Vision + OCR |
| `SAWTI_MODEL_DEMARCHES` | `claude-haiku-5-5` | Tâche de fond peu coûteuse |

**Latence.** Si la phase 4 mesure plus de 1,5 s pour l'orchestrateur, essayer `claude-haiku-5-5` sur l'orchestrateur et comparer sur les 20 conversations d'évaluation. C'est un choix à faire sur des chiffres, avec l'équipe.

Points techniques pour Claude Code (API Anthropic, décembre 2026) :

- SDK Python officiel `anthropic`, appels `client.messages.create(...)` ou `.stream(...)`. Ne jamais utiliser d'adaptateur « compatible OpenAI ».
- Avec `claude-opus-5-5`, la réflexion ne peut pas être désactivée : on règle la profondeur avec `output_config={"effort": "low"}`. Ne pas envoyer `budget_tokens` ni `thinking: {"type": "disabled"}` (erreur 400).
- `tool_choice` forcé (`any` ou `tool`) renvoie une erreur 400 sur ce modèle : utiliser `auto`, `strict: true` sur chaque outil, et le prompt système pour guider.
- Toujours vérifier `stop_reason` avant de lire la réponse (cas `refusal`). Activer le repli côté serveur : `betas=["server-side-fallback-2026-07-01"]` et `fallbacks="default"`.
- Plusieurs appels d'outils dans une même réponse : les exécuter en parallèle et renvoyer tous les `tool_result` dans **un seul** message.
- Mettre le prompt système et la liste d'outils en cache (`cache_control`) : ils sont identiques à chaque tour.
- Lire `claude-api` (la doc officielle) avant d'écrire ce code, les noms exacts de paramètres doivent venir de la documentation.

### 3.5 Sortie structurée de l'agent : un pivot français dans le même appel

À chaque tour, l'orchestrateur renvoie un JSON (sortie structurée) :

```json
{
  "compris_fr": "Elle dit que le père ne paie plus la pension depuis 8 mois.",
  "reponse_fr": "J'ai compris : il ne paie plus depuis 8 mois. C'est bien ça ?",
  "reponse_darija": "فهمتك: ما عادش يخلّص من 8 شهور، صحيح؟",
  "type": "confirmation"
}
```

- Elle n'entend que `reponse_darija`.
- Le vérificateur et les juristes travaillent sur la version française.
- Pas de traduction séparée (elle ajouterait 1 à 2 s et cumulerait les erreurs).

**Langue.** L'agent parle une darija « commune », en graphie arabe, sans un mot de français. Les termes techniques viennent du glossaire `content/glossaire.yaml` (par exemple « النفقة » pour la pension, « الإعانة العدلية » pour l'aide juridique), validé par des locutrices de plusieurs régions. Elle, en revanche, peut mélanger français et darija : l'ASR doit le comprendre.

### 3.6 Les serveurs MCP et leurs outils

| Serveur | Outil | Ce qu'il fait | Garde-fou |
|---|---|---|---|
| `mcp-dossier` | `enregistrer_situation(cle, valeur)` | Note une information **confirmée** | Clés et valeurs d'une liste fermée |
| | `programmer_rappel(date, motif)` | Crée un rappel | Date validée |
| | `transferer_humain(motif)` | Passe la main à une personne | Toujours disponible |
| | `urgence()` | Transfert vers le 1899 ou une personne de confiance | Aussi déclenché par le code, sans LLM |
| | `effacer_dossier()` | « Efface tout » | Suppression en cascade, trace d'audit sans contenu |
| `mcp-droits` | `chercher_droits(session_id)` | Lance le moteur de règles : droits éligibles, raison, source, **informations manquantes** | Déterministe, testé |
| | `lire_fiche(droit_id, partie)` | Partie d'une fiche validée (c'est quoi, pièces, où aller, délai) | Texte signé par un juriste, lu tel quel |
| | `chercher_article(question)` | Cite un article du CSP ou d'une loi mot pour mot | Cite, ne conclut jamais |
| | `trouver_bureau(type, gouvernorat)` | Bureau CNSS, tribunal, association le plus proche | Données statiques versionnées |
| `mcp-recherche` | `chercher_sources_officielles(question)` | Recherche sur une **liste blanche** de sites officiels tunisiens | La question ne contient aucune donnée personnelle |
| `mcp-documents` | `analyser_document(image_id)` | OCR d'un courrier : type, dates, urgence | Types de documents connus seulement |

Seul l'orchestrateur peut déclencher `urgence()`. Le sous-agent documents n'a aucun accès au dossier.

**Quand le catalogue ne suffit pas, cascade en 4 niveaux :**

1. Pas compris : reformuler plus simplement, avec un exemple. Au 2e échec, proposer les touches 1/2/3.
2. Hors catalogue : `chercher_sources_officielles`.
3. Réponse prudente : le vérificateur ne l'accepte que si l'agent dit clairement que l'information n'est pas validée, et propose l'aide juridique gratuite.
4. Rien de fiable : « je ne sais pas », proposer un humain ou un rappel.

Chaque question hors catalogue va, sans identité, dans une file « questions sans fiche » que les juristes consultent.

### 3.7 Le moteur de règles

Règle d'exemple, `content/regles/fonds_garantie_pension.yaml` :

```yaml
id: fonds_garantie_pension
source: "à compléter par le juriste (CSP + texte du fonds)"
statut_reel: "En vigueur, réforme en concertation"
version: 2026-12-12
valideur: null           # rempli par le juriste
quand:
  tout:
    - statut_marital: { egal: divorcee }
    - nb_enfants: { min: 1 }
    - pension_payee: { egal: false }
urgence: 1
tests:
  - situation: { statut_marital: divorcee, nb_enfants: 2, pension_payee: false }
    attendu: eligible
  - situation: { statut_marital: divorcee, nb_enfants: 2 }
    attendu: manque [pension_payee]
```

Le moteur (~100 lignes) gère `tout`, `un_parmi`, `egal`, `min`, `max`, `dans`, et renvoie pour chaque droit : `eligible`, `non_eligible` ou `manque [cles]`. Plus tard, si le catalogue grandit beaucoup : OpenFisca.

**Catalogue initial (3 droits complets, puis les 13 du dossier) :**

1. Fonds de garantie de la pension alimentaire et de la rente de divorce
2. Aide juridique et assistance judiciaire gratuites
3. Amen social (loi organique 2019-10)

Tout le contenu juridique est marqué « à valider par un juriste » tant qu'un juriste ne l'a pas signé.

### 3.8 Le vérificateur

Code déterministe appliqué à `reponse_fr` **et** `reponse_darija` avant la voix :

1. Chaque montant, date, durée, numéro d'article et nom de droit apparaît dans un résultat d'outil de la session.
2. Aucune formule de promesse interdite (« tu vas obtenir », « c'est sûr »…), liste en YAML.
3. Une seule question par réponse, réponse courte (seuil configurable).
4. `reponse_darija` : aucune lettre latine, aucun mot français transcrit (liste de contrôle), termes techniques pris dans le glossaire.

Échec : l'agent refait une fois avec le motif du refus. Deuxième échec : Dalila lit la fiche validée. Chaque blocage est compté et affiché.

### 3.9 Données, sécurité, loi 2004-63

| Promesse | Mécanisme |
|---|---|
| Aucun transfert à l'étranger | En production : LLM, ASR, TTS dans les conteneurs, réseau sortant bloqué. Démo : services cloud (Claude, edge-tts) **sur données fictives seulement** |
| Voix supprimées sous 24 h | Audio non écrit sur disque par défaut. Sinon, purge planifiée à 24 h |
| Rien de lisible sur un téléphone partagé | Dossier côté serveur, derrière un code à 4 chiffres, nom et icône neutres |
| Chiffrement | TLS partout, colonnes sensibles chiffrées (pgcrypto ou applicatif), disque chiffré |
| Numéro protégé | Empreinte HMAC du numéro. Le numéro en clair n'existe que dans la file des rappels, effacé après l'appel |
| Statistiques jamais individuelles | Schéma `stats` séparé, événements sans identité, agrégation quotidienne, cases < 5 masquées, rôle SQL sans accès à `dossier` |
| Consentement oral (point INPDP) | Clip de consentement, réponse horodatée avec la version du texte lu. Seul audio conservé |
| Mode urgence | Phrase choisie à l'inscription stockée en empreinte normalisée, vérifiée à chaque tour avant toute logique, transfert sans changer le ton |
| Accès par rôle | utilisatrice, agente relais, juriste (catalogue), ministère (stats), admin. Chaque lecture de dossier journalisée |

### 3.10 Modèle de données

| Table | Schéma | Champs principaux |
|---|---|---|
| `utilisatrice` | dossier | id, hmac_telephone, code_hash, cree_le, derniere_activite |
| `consentement` | dossier | id, utilisatrice_id, version_texte, audio_ref, horodatage |
| `situation` | dossier | utilisatrice_id, cle, valeur (chiffrée), confirmee, maj_le |
| `session` | dossier | id, utilisatrice_id, canal, debut, fin |
| `tour` | dossier | id, session_id, texte_asr (purgé à 24 h), reponse, appels_outils, verdict_verificateur, latences_ms |
| `droit_trouve` | dossier | utilisatrice_id, droit_id, regle_version, statut |
| `rappel` | dossier | id, utilisatrice_id, a_faire_le, motif, etat |
| `question_sans_fiche` | stats | id, question_fr (sans identité), jour |
| `evenement` | stats | type, droit_id, gouvernorat, tranche_age, jour (aucune clé vers dossier) |

### 3.11 API

| Point d'entrée | Rôle |
|---|---|
| `WS /ws/call` | Un appel : audio PCM 16 kHz vers le serveur ; transcriptions, audio, outils appelés et latences vers le navigateur |
| `POST /api/call/start` | Simule l'appel au numéro vert ou le code court + rappel |
| `GET /api/droits/{id}` | Fiche publique d'un droit |
| `GET /api/me/dossier` | Dossier, après le code à 4 chiffres |
| `GET /api/stats/agregats` | Écran ministère, schéma `stats` uniquement |
| `GET /health` | État des services (ASR chargé, LLM joignable, base) |

---

## 4. Structure du dépôt

```
sawti/
├── CLAUDE.md                     # règles pour Claude Code (créé en phase 0)
├── PLAN_SAWTI.md                 # ce fichier
├── README.md                     # vision, schéma, tableau « construit / simulé », résultats des évaluations
├── .env.example                  # toutes les variables, sans valeurs secrètes
├── docker-compose.yml
├── content/                      # le savoir juridique, sans code, relu par des juristes
│   ├── droits/                   # une fiche par droit (YAML)
│   ├── regles/                   # règles d'éligibilité + cas de test
│   ├── glossaire.yaml            # notion -> mot darija imposé
│   ├── promesses_interdites.yaml
│   ├── mots_francais_interdits.yaml
│   ├── bureaux/                  # adresses et horaires par gouvernorat
│   └── sites_officiels.yaml      # liste blanche pour la recherche
├── api/sawti/
│   ├── main.py                   # FastAPI : WebSocket d'appel + routes
│   ├── config.py                 # lecture des variables d'environnement
│   ├── voice/                    # vad.py, asr.py (LinTO/Vosk), tts/ (edge.py, silma.py, base.py)
│   ├── agent/                    # loop.py, llm/ (base.py, claude.py, local.py), prompts/, verifier.py, safety.py, subagents.py
│   ├── demarches/                # agent hors appel (dernière phase)
│   ├── dossier/                  # modèles SQLAlchemy, chiffrement, HMAC
│   ├── stats/
│   └── metrics.py                # chronométrage par étape
├── mcp_servers/
│   ├── dossier/server.py
│   ├── droits/server.py
│   ├── recherche/server.py
│   ├── documents/server.py
│   └── rules/                    # engine.py, loader.py, models.py
├── evals/
│   ├── conversations/            # 20 conversations-types + droits attendus
│   └── run_evals.py
├── tests/                        # test_rules.py, test_tools.py, test_verifier.py, test_safety.py, test_agent_loop.py
├── web/src/pages/                # Phone.tsx, AgentPanel.tsx, Dashboard.tsx
├── models/                       # modèles téléchargés (ignoré par Git)
└── scripts/                      # download_models.sh, seed_demo.py
```

Deux séparations à ne jamais casser : `content/` contre le code (le droit n'est pas dans le programme), et `mcp_servers/` contre `agent/` (les outils ne savent rien du LLM, l'agent ne sait rien de la loi).

---

## 5. Clés API, comptes et accès à obtenir

| # | Quoi | Obligatoire ? | Pour quoi | Où l'obtenir | Variable |
|---|---|---|---|---|---|
| 1 | **Compte Claude Console + clé API Anthropic** | **Oui**, dès la phase 2 | LLM de la démo (orchestrateur, sous-agents, vision pour les documents, recherche web en liste blanche) | Sur ta machine, le plus simple est `ant auth login` (connexion par navigateur à un compte Claude Console, aucune clé à copier). Sinon, crée une clé sur [platform.claude.com](https://platform.claude.com) › API Keys. Ajoute un moyen de paiement ou des crédits, et fixe une limite de dépenses mensuelle | `ANTHROPIC_API_KEY` (si pas de `ant auth login`) |
| 2 | Compte GitHub | Oui | Dépôt, intégration continue (GitHub Actions) | github.com | aucune |
| 3 | Docker Desktop (ou Docker Engine) | Oui | `docker compose up` | docker.com | aucune |
| 4 | Modèle LinTO ar-tn 0.1 | Oui, **sans clé** | ASR | [huggingface.co/linagora/linto-asr-ar-tn-0.1](https://huggingface.co/linagora/linto-asr-ar-tn-0.1), téléchargé par `scripts/download_models.sh` | aucune |
| 5 | edge-tts | Oui pour la démo, **sans clé** | Voix ar-TN-ReemNeural | `pip install edge-tts` (service non officiel de Microsoft Edge) | aucune |
| 6 | Jeton Hugging Face | Non (seulement si un modèle demande d'accepter des conditions) | Téléchargement de modèles | huggingface.co › Settings › Access Tokens, en lecture seule | `HF_TOKEN` |
| 7 | silma-tts-derja | Non (alternative locale) | TTS hors ligne | [huggingface.co/Ghazouaniwala/silma-tts-derja](https://huggingface.co/Ghazouaniwala/silma-tts-derja), vérifier la licence sur la fiche avant usage | aucune |
| 8 | Clé Azure AI Speech | Non (plan B officiel si edge-tts casse) | Mêmes voix ar-TN, avec contrat et SLA | portal.azure.com › créer une ressource « Speech » | `AZURE_SPEECH_KEY`, `AZURE_SPEECH_REGION` |
| 9 | Convention avec un opérateur tunisien (Tunisie Telecom, Ooredoo ou Orange Tunisie) | Non pour la démo, **oui pour le pilote** | Code court, numéro vert, rappel gratuit, trunk SIP vers Asterisk | Démarche commerciale et institutionnelle, idéalement portée par le ministère (modèle Ahmini, *803#) | `SIP_*` (phase 10) |
| 10 | Déclaration et autorisation INPDP | **Oui avant toute donnée réelle** | Données sensibles, consentement oral | inpdp.tn | aucune |
| 11 | GPU hébergé en Tunisie (CNI, ministère, ou hébergeur local) | Non pour la démo, oui pour la production | LLM ouvert local | Avec le client (ministère ou PNUD) | `LOCAL_LLM_URL` |

**Variables internes à générer soi-même (pas de compte) :** `SAWTI_HMAC_SECRET`, `SAWTI_DB_ENCRYPTION_KEY`, `POSTGRES_PASSWORD`. Les générer avec `python -c "import secrets; print(secrets.token_urlsafe(32))"`.

**Règles de sécurité des clés :**

- Ne jamais committer `.env`. Seul `.env.example` est dans Git.
- Pour Claude Code lui-même : si Claude Code signale que sa propre connexion (`/login`) expire, relance `/login` avant de continuer. Sinon il peut basculer sur la connexion `ant auth login`, et la conversation serait facturée sur le compte Console.
- Données réelles interdites tant que le LLM, le TTS ou l'ASR passent par un service cloud.

**Coût :** l'API Claude est facturée à l'usage (tarifs sur platform.claude.com). Fixe une limite de dépenses mensuelle dans la Console avant de lancer les évaluations, qui rejouent beaucoup de conversations. edge-tts, LinTO et silma sont gratuits.

`.env.example` à créer en phase 0 :

```dotenv
# LLM (démo)
ANTHROPIC_API_KEY=
SAWTI_LLM_BACKEND=claude            # claude | local
SAWTI_MODEL_ORCHESTRATEUR=claude-opus-5-5
SAWTI_EFFORT_ORCHESTRATEUR=low
SAWTI_MODEL_JURIDIQUE=claude-opus-5-5
SAWTI_EFFORT_JURIDIQUE=medium
SAWTI_MODEL_DOCUMENTS=claude-opus-5-5
SAWTI_MODEL_DEMARCHES=claude-haiku-5-5
LOCAL_LLM_URL=http://localhost:11434

# Voix
SAWTI_TTS_BACKEND=edge              # edge | silma | azure
SAWTI_EDGE_VOICE=ar-TN-ReemNeural
AZURE_SPEECH_KEY=
AZURE_SPEECH_REGION=
LINTO_MODEL_DIR=./models/linto-asr-ar-tn-0.1
HF_TOKEN=

# Base et secrets internes
POSTGRES_PASSWORD=
DATABASE_URL=postgresql+psycopg://sawti:${POSTGRES_PASSWORD}@db:5432/sawti
SAWTI_HMAC_SECRET=
SAWTI_DB_ENCRYPTION_KEY=

# Comportement
SAWTI_MAX_TOOL_CALLS_PER_TURN=2
SAWTI_WAIT_CLIP_AFTER_MS=1500
SAWTI_AUDIO_RETENTION_HOURS=24
```

---

## 6. Plan d'exécution par phases

Chaque phase se termine par des tests verts et une démonstration courte. L'agent marche d'abord **en texte**, la voix vient ensuite : si la voix pose problème, tout le reste reste démontrable au clavier.

### Phase 0 : fondations
- Dépôt, `CLAUDE.md`, `.env.example`, `.gitignore`, `pyproject.toml` (uv ou pip), ruff, mypy, pytest.
- `docker-compose.yml` avec `db` (PostgreSQL 16), `api`, `web`.
- GitHub Actions : lint, typage, tests sur chaque push.
- `GET /health`.

**Fin de phase :** `docker compose up` démarre, `/health` répond, la CI est verte.

### Phase 1 : le savoir juridique (sans LLM)
- Format YAML des règles et des fiches (modèles Pydantic), `loader.py`, `engine.py`.
- Les 3 droits complets : règles, fiches (c'est quoi, es-tu concernée, pièces, où aller, délai, ensuite), cas de test.
- `glossaire.yaml`, `promesses_interdites.yaml`, `mots_francais_interdits.yaml`, `sites_officiels.yaml`, bureaux fictifs pour 2 gouvernorats.
- `test_rules.py` exécute automatiquement les cas `tests:` de chaque règle.

**Fin de phase :** chaque règle a au moins un cas `eligible`, un `non_eligible` et un `manque`, tous verts.

### Phase 2 : les serveurs MCP
- `mcp-dossier` et `mcp-droits` avec FastMCP, entrées et sorties Pydantic.
- Base `dossier` : tables, chiffrement des colonnes sensibles, HMAC du numéro, migrations Alembic.
- `test_tools.py` : chaque outil testé sans LLM.

**Fin de phase :** on peut appeler chaque outil depuis un client MCP de test et retrouver la situation en base.

### Phase 3 : l'agent en texte
- Interface `LLM` + `ClaudeLLM` (SDK `anthropic`, boucle manuelle, au plus 2 appels d'outils par tour, prompt système et outils en cache).
- Prompt système `agent/prompts/systeme.md` : une question à la fois, toujours faire confirmer, toujours dire l'incertitude, jamais un droit sans outil, darija commune en graphie arabe, glossaire.
- Sortie structurée `compris_fr` / `reponse_fr` / `reponse_darija`.
- `safety.py` : phrase d'urgence et « efface tout » avant le LLM.
- `verifier.py` avec ses 4 contrôles, refaire une fois, sinon lire la fiche.
- Sous-agent juridique appelé par `deleguer_juridique`, en parallèle de la confirmation.
- Interface de test en ligne de commande : `python -m sawti.cli`.

**Fin de phase :** au clavier, le scénario « femme divorcée, 2 enfants, pension impayée depuis 8 mois » fait découvrir le fonds de garantie et l'aide juridique, puis demande les revenus pour Amen social. Un test montre une réponse bloquée par le vérificateur.

### Phase 4 : la voix dans le navigateur
- `voice/asr.py` : LinTO via Vosk en streaming, `scripts/download_models.sh`.
- `voice/vad.py` : Silero VAD, coupure de Dalila si elle parle par-dessus.
- `voice/tts/` : interface `speak()`, implémentations `edge` (ar-TN-ReemNeural) et `silma`, synthèse phrase par phrase, clip d'attente.
- `WS /ws/call` et page `Phone.tsx` (micro, bouton raccrocher, touches 1/2/3 et 0).
- `metrics.py` : chronométrage de chaque étape.

**Fin de phase :** un appel complet à la voix dans le navigateur, latence mesurée et affichée. Décision chiffrée : orchestrateur sur `claude-opus-5-5` ou sur `claude-haiku-5-5`.

### Phase 5 : les évaluations
- 20 conversations-types en darija dans `evals/conversations/` (divorce, veuvage, violence avec mode urgence, ouvrière agricole, hors catalogue, ASR bruité, « efface tout »…), chacune avec ses droits attendus.
- `run_evals.py` : droits trouvés, faux droits, réponses bloquées, nombre de tours, latence. Sortie en tableau Markdown copiée dans le README.
- Ajuster le prompt et les outils jusqu'à des chiffres stables.

**Fin de phase :** un rapport reproductible, aucune affirmation juridique non sourcée qui passe le vérificateur.

### Phase 6 : panneau agent et écran ministère
- `AgentPanel.tsx` : outils appelés, verdicts du vérificateur, latences, en direct.
- Schéma `stats`, événements sans identité, agrégats quotidiens, masquage des cases < 5.
- `Dashboard.tsx` sur données générées (`scripts/seed_demo.py`), clairement marqué « données fictives ».

**Fin de phase :** la démo complète se joue de bout en bout, panneau ouvert à côté.

### Phase 7 : documents et recherche officielle
- `mcp-recherche` : `chercher_sources_officielles` limité à `sites_officiels.yaml` (démo : outil de recherche web de Claude avec `allowed_domains` ; production : index local mis à jour chaque nuit).
- `mcp-documents` : `analyser_document` (démo : vision de Claude sur courriers fictifs ; production : OCR local).
- File « questions sans fiche ».

**Fin de phase :** une question hors catalogue reçoit une réponse prudente avec lien officiel, et un jugement fictif photographié est expliqué en darija.

### Phase 8 : sécurité et conformité
- Consentement oral horodaté, purge des audios à 24 h, « efface tout » en cascade, journal des accès, rôles.
- `test_safety.py` : urgence détectée avant le LLM, aucun dossier lisible par le rôle ministère.
- Documentation INPDP : registre des traitements, flux de données, durées de conservation.

**Fin de phase :** tous les tests de sécurité verts, document de conformité dans `docs/`.

### Phase 9 : agent « démarches » (hors appel, dernière phase)
- Tâche de fond après l'appel : liste des pièces, bureau le plus proche (`trouver_bureau`), dates limites, rappels (`programmer_rappel`).
- Mêmes outils MCP, modèle `SAWTI_MODEL_DEMARCHES`.
- Peut être retiré sans toucher au reste : il ne fait que lire le dossier et écrire des rappels.

**Fin de phase :** après un appel, `GET /api/me/dossier` montre la liste préparée.

### Phase 10 : vers le pilote (production)
- `LocalLLM` : modèle ouvert avec appel d'outils via vLLM ou Ollama, comparé à Claude sur les 20 conversations.
- TTS sous licence propre : enregistrer une voix tunisienne dont l'équipe possède les droits et entraîner une synthèse légère.
- Téléphonie : Asterisk + trunk SIP de l'opérateur, code court et rappel, adaptateur `voice/gateway_sip.py`.
- Réseau sortant bloqué, hébergement chez le client (CNI ou ministère), sauvegarde chiffrée quotidienne.
- Validation juridique des fiches, extension aux 13 droits du dossier.
- Plus tard : appli Android (Flutter + LinTO Android, hors ligne), WhatsApp, agente relais, langue des signes.

---

## 7. Ce qui est simulé dans la démo (à dire au jury)

| Brique | Démo | Cible |
|---|---|---|
| Code court et rappel | Page « téléphone » dans le navigateur | Opérateur + Asterisk |
| LLM | Claude (cloud), données fictives | Modèle ouvert hébergé en Tunisie |
| Voix | edge-tts (non officiel) ou silma (non commercial) | Synthèse entraînée sur une voix qui nous appartient |
| Tableau de bord | Données générées | Agrégats réels |
| Contenu juridique | Rédigé par l'équipe, « à valider » | Signé par les administrations |

---

## 8. Risques et parades

| Risque | Parade |
|---|---|
| Le LLM comprend mal la darija transcrite | Confirmation systématique, exemples dans le prompt, 20 conversations d'évaluation |
| LinTO entend mal (bruit, accents) | Casque-micro filaire, touches 1/2/3, saisie texte de secours dans le panneau |
| edge-tts change ou bloque | Bascule `SAWTI_TTS_BACKEND=silma` ou `azure`, sans changer le code |
| Latence trop longue | 2 appels d'outils au plus, clip d'attente, essai de `claude-haiku-5-5` sur l'orchestrateur |
| Réseau coupé pendant la démo | Vidéo de secours enregistrée ; en cible, tout est local |
| Erreur juridique | Vérificateur, statut réel affiché, « je ne sais pas » plutôt qu'une invention |
| Fuite de données | Aucune donnée réelle avant la production locale et l'autorisation INPDP |

---

## 9. Ce qu'il faut montrer au jury technique

1. Le schéma de la boucle agent, outils, vérificateur.
2. Le panneau qui affiche en direct les outils appelés et les latences.
3. Un exemple de réponse bloquée par le vérificateur.
4. Les chiffres des 20 conversations d'évaluation.
5. Le dossier `content/` : « le droit est dans des données testées, pas dans le modèle ».

---

## 10. Questions encore ouvertes

- Quel juriste ou quelle association relit les fiches ?
- Licence exacte de silma-tts-derja (à vérifier sur sa fiche Hugging Face avant usage).
- Quel modèle ouvert pour la production, après comparaison sur les évaluations.
- Quel opérateur et quel code court, à négocier avec le ministère.

---

## 11. Règles pour Claude Code (à recopier dans CLAUDE.md)

- Travailler une phase à la fois et s'arrêter à la fin de chaque phase.
- Ne jamais mettre de droit, de montant ou de délai dans le code : tout est dans `content/`.
- Les outils MCP ne dépendent pas du LLM ; l'agent ne contient aucune règle juridique.
- Toute nouvelle règle arrive avec ses cas de test.
- Tester chaque outil et le vérificateur sans LLM.
- Ne jamais committer `.env`, de clés, ni de données réelles.
- Ne télécharger des modèles que depuis `huggingface.co` ou les dépôts officiels.
- Pour l'API Claude : SDK Python `anthropic` officiel, noms de paramètres vérifiés dans la documentation, pas d'adaptateur « compatible OpenAI ».
- Écrire le code et les commentaires en anglais ou en français, mais les messages destinés aux femmes en darija, en graphie arabe, avec le glossaire.
