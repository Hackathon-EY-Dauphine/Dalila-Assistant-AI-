# Dalila : avancement et travail en équipe

> État au 12 décembre 2026, après la phase 2. Phase 3 en cours, sur un LLM local (Ollama). Ce document dit ce qui existe, comment démarrer, et comment se répartir la suite sans se marcher dessus.
> Le plan complet est dans [PLAN_SAWTI.md](../PLAN_SAWTI.md), les règles de code dans [CLAUDE.md](../CLAUDE.md).

---

## 1. Où on en est

| Phase | Contenu | État |
|---|---|---|
| 0 | Fondations : FastAPI `/health`, Docker Compose, CI GitHub Actions | ✅ fait |
| 1 | Savoir juridique : 3 droits (règles, fiches fr/darija, cas de test), moteur de règles, glossaire, listes de contrôle | ✅ fait, contenu **à valider** |
| 2 | Serveurs MCP `mcp-dossier` et `mcp-droits`, base `dossier` chiffrée, migrations Alembic | ✅ fait |
| 3 | Agent en texte : boucle LLM, prompt, vérificateur, sécurité, sous-agent juridique, CLI | ✅ fait : CLI `py -3.12 -m sawti.cli --debug`, LLM local Ollama + `qwen3.5:4b` (`ClaudeLLM` pas encore écrit) |
| 4 | Voix : ASR LinTO/Vosk, VAD Silero, TTS edge-tts/silma, WebSocket d'appel, page « téléphone » | ✅ fait (branche `phase-4/voix`) : appel complet dans le navigateur, latences mesurées. silma et azure pas branchés. Latence mesurée 18 à 32 s par tour (LLM local 10 à 26 s, edge-tts 2,6 à 4,4 s) : loin des 2 à 3 s visées |
| 5 | Évaluations : 20 conversations-types et `run_evals.py` | ✅ fait (branche `phase-5/evaluations`) : audit = 0 affirmation non sourcée, sécurité 100 %, droits trouvés 60 % avec `qwen3.5:4b` (il oublie de noter une information sur quatre). Le vérificateur lit maintenant les nombres en lettres. Résultats dans le README |
| 6 | Panneau agent et écran ministère, schéma `stats` | ✅ fait (branche `phase-6/panneau-stats`) |
| 7 | `mcp-recherche` (sites officiels) et `mcp-documents` (OCR de courriers) | ✅ fait (branche `phase-7/documents-recherche`) : index local des sites de la liste blanche (3 sites sur 7 joignables le 13/12/2026), réponse prudente contrôlée par le vérificateur, photo d'un courrier lue par un modèle de vision (type et dates seulement), file « questions sans fiche » |
| 8 | Sécurité et conformité : consentement, purge 24 h, rôles, dossier INPDP | ✅ fait (branche `phase-8/securite-conformite`) : consentement oral demandé par le code avant l'agent, rôles par jeton + rôle SQL `sawti_stats_lecture`, `GET /api/me/dossier` (numéro + code, blocage après 5 essais), journal des accès, purge horaire, « efface tout » qui efface aussi les photos. Dossier : [CONFORMITE_INPDP.md](CONFORMITE_INPDP.md) (écarts restants au §7) |
| 9 | Agent « démarches » après l'appel | ⏳ à faire, après la phase 3 |
| 10 | Vers le pilote : LLM local, voix sous licence, téléphonie | plus tard |

Aujourd'hui : 234 tests verts (phase 8), ruff et mypy stricts sans erreur, `docker compose up` lance la base, les migrations, l'API, les deux serveurs MCP et le front.

### Ce qui existe déjà dans le code

```
content/                      le droit, sans code (YAML), relu par des juristes
  situation_cles.yaml         liste FERMÉE des informations qu'on peut noter
  regles/  droits/            3 droits : fonds de garantie, aide judiciaire, Amen social
  glossaire.yaml  mots_francais_interdits.yaml  promesses_interdites.yaml
  sites_officiels.yaml  bureaux/ (fictifs : Tunis, Kairouan)  urgence.yaml  articles/ (vide)
mcp_servers/
  rules/                      moteur de règles, chargement de content/, normalisation arabe
  dossier/                    serveur MCP : situation, rappels, transferts, urgence, effacement
  droits/                     serveur MCP : chercher_droits, lire_fiche, chercher_article, trouver_bureau
api/sawti/
  main.py  config.py          FastAPI, GET /health, variables d'environnement
  dossier/                    modèles SQLAlchemy, chiffrement AES-GCM, HMAC du numéro
api/alembic/                  migrations (schémas dossier et stats)
web/                          Vite + React + TS (page provisoire)
scripts/demo_mcp.py           appelle chaque outil MCP par HTTP
tests/                        test_rules, test_content, test_tools, test_health
```

### Décisions déjà prises (ne pas défaire sans en parler)

- **L'agent ne connaît pas la loi.** Tout droit, montant ou délai vient d'un outil MCP, donc de `content/`. Jamais dans le code ni dans le prompt.
- **SDK MCP 2.x.** `FastMCP` s'appelle maintenant `MCPServer` (`from mcp.server.mcpserver import MCPServer`). Un refus prévu passe par `Refus` → `ToolError`, sinon le message est masqué.
- **`mcp-droits` n'a aucun accès à la base.** `chercher_droits(situation)` reçoit la situation, que la boucle d'agent lit avec `mcp-dossier.lire_situation`.
- **Le `session_id` est injecté par la boucle d'agent**, jamais choisi par le LLM.
- **LLM : local d'abord, gratuit.** L'équipe n'a pas de clé API payante. La phase 3 se fait avec **Ollama + `qwen3.5:4b`** en local (gratuit, rien ne sort de la machine). Le code passe par l'interface `LLM` et un backend « compatible OpenAI » : on pourra basculer plus tard vers une API gratuite plus forte (Groq, Gemini…) ou vers Claude, en changeant seulement `.env`. Voir §2bis.
- **Contenu juridique à vérifier.** Les fonds de garantie demandent un jugement (`jugement_pension`). Aucun article de loi n'a été recopié de mémoire. Tout est marqué « à valider ».

---

## 2. Démarrer sur sa machine (≈ 15 min)

Prérequis : Git, Docker Desktop, Python **3.12**, Node 22.

```bash
git clone https://github.com/Hackathon-EY-Dauphine/Sawti-Assistant-AI-.git
cd Sawti-Assistant-AI-
cp .env.example .env
```

Dans `.env`, générer les trois secrets internes (une valeur différente pour chacun) :

```bash
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

→ `POSTGRES_PASSWORD`, `SAWTI_HMAC_SECRET`, `SAWTI_DB_ENCRYPTION_KEY`. Dans `DATABASE_URL`, remplacer `CHANGE_ME` par le même `POSTGRES_PASSWORD`.

```bash
docker compose up --build -d             # db, migrate, api, mcp-dossier, mcp-droits, web
pip install -r requirements.txt          # versions exactes ; dans un venv ou non, au choix
ruff check . && mypy && pytest           # tout doit être vert
python scripts/demo_mcp.py               # appelle chaque outil MCP
```

- API : http://localhost:8000/health · Front : http://localhost:5173
- Serveurs MCP : http://127.0.0.1:8101/mcp (dossier), http://127.0.0.1:8102/mcp (droits)
- Si le port 5433, 8000 ou 5173 est déjà pris, le changer dans `.env` (`SAWTI_*_PORT`).

**Données fictives uniquement.** Tant que le LLM, l'ASR ou le TTS passent par le cloud, aucune vraie situation, aucun vrai numéro (loi 2004-63).

---

## 2bis. Le LLM : Ollama en local, et comment changer plus tard

### Pourquoi un LLM ?

Le moteur de règles et les outils MCP sont du code : ils répondent juste, mais ils ne savent pas *parler*. Le LLM comprend la darija, choisit la question suivante, fait confirmer, décide quel outil appeler et formule la réponse. Il ne décide jamais du droit : le moteur de règles décide, et le vérificateur bloque toute invention.

### Installation (gratuite, sans compte)

1. Installer Ollama : https://ollama.com/download
2. Télécharger le modèle (≈ 3,3 Go) : `ollama pull qwen3.5:4b`
3. Vérifier : `ollama list`, puis `curl http://localhost:11434/api/version`

Une carte graphique NVIDIA accélère beaucoup, mais ce n'est pas obligatoire (plus lent sur CPU). Prévoir environ 8 Go de RAM libre.

### Réglages dans `.env`

```dotenv
SAWTI_LLM_BACKEND=compatible              # compatible (Ollama, Groq, Gemini…) | claude (plus tard)
SAWTI_LLM_URL=http://localhost:11434/v1   # Ollama local
SAWTI_LLM_MODEL=qwen3.5:4b
SAWTI_LLM_API_KEY=                        # vide pour Ollama
```

Depuis un conteneur Docker, Ollama sur la machine hôte se joint par `http://host.docker.internal:11434/v1`.

### Limites connues du modèle local

- **La darija est faible.** Un modèle de 4 milliards de paramètres glisse vers l'arabe standard ou le français. Le vérificateur bloquera plus souvent, et Dalila lira alors la fiche validée.
- **Il est lent** sur une petite carte graphique, souvent au-delà des 2 à 3 s visées par tour.
- **Ses appels d'outils sont moins fiables.**

C'est suffisant pour **construire et tester** la boucle, le vérificateur et la sécurité. Pour la **démo devant le jury**, viser un modèle plus fort.

### Passer plus tard à un modèle plus fort (seulement `.env` change)

| Option | Coût | Remarque |
|---|---|---|
| Groq (modèles ouverts) | gratuit, sans carte (à vérifier sur leur site) | très rapide ; environ 1 000 requêtes/jour par modèle selon des sources tierces |
| Google Gemini (AI Studio) | gratuit, sans carte (à vérifier) | le plus fort des gratuits ; quotas journaliers parfois très bas |
| Claude (Anthropic) | payant à l'usage, carte ou crédits | meilleure darija ; à demander aux organisateurs du hackathon (crédits) |

Attention : avec les offres gratuites, les données envoyées peuvent servir à entraîner les modèles du fournisseur. C'est acceptable **seulement** parce que tout est fictif. Une clé API se crée chacun pour soi, ne se partage pas et ne se commite jamais.

Pour choisir, on mesure au lieu de deviner : la phase 5 rejoue 20 conversations-types et compare les modèles (droits trouvés, réponses bloquées, nombre de tours, latence).

---

## 3. Travailler en parallèle avec Git et GitHub

### Règles

1. **Une branche par lot**, jamais de travail direct sur `main` : `lot-b/verificateur`, `lot-c/asr-linto`…
2. **Pull request vers `main`** quand un morceau marche, avec la CI verte et **une relecture** par quelqu'un d'autre.
3. **Petites PR, souvent.** Rebaser sur `main` au moins une fois par jour : `git fetch && git rebase origin/main`.
4. **Rester dans son dossier.** Chaque lot (section 4) a ses dossiers. Pour toucher au dossier d'un autre lot, prévenir son responsable.
5. **Fichiers partagés, à modifier avec prudence** (conflits fréquents) : `pyproject.toml` et `requirements.txt` (dépendances : toujours les deux ensemble), `docker-compose.yml`, `.env.example`, `CLAUDE.md`, `README.md`, `api/sawti/main.py`, `api/sawti/config.py`. On y fait de petites modifications isolées, et on le signale dans la PR.
6. **Migrations Alembic** : une seule à la fois. Avant `alembic revision --autogenerate`, se mettre à jour sur `main`. S'il y a deux « heads » : `alembic merge heads`.
7. **Nouvelle règle de droit = nouveaux cas de test** dans le même YAML (`eligible`, `non_eligible`, `manque`).
8. **Messages de commit** : `Lot B : vérificateur, contrôle des montants`.

### À régler une fois sur GitHub (responsable du dépôt)

Settings › Branches › règle sur `main` : *Require a pull request* (1 approbation) et *Require status checks to pass* (jobs `python`, `web`, `compose`).

### Si vous utilisez Claude Code

Il lit `CLAUDE.md` tout seul. Commencez par : « Lis PLAN_SAWTI.md et docs/AVANCEMENT.md. Je travaille sur le lot X, uniquement dans les dossiers du lot. »

---

## 4. Les lots de travail

Chaque lot peut démarrer **dès maintenant** grâce aux contrats de la section 5. Les intégrations entre lots se font à la fin.

| Lot | Contenu | Dossiers | Peut démarrer | Dépend de | Clé API ? | Responsable |
|---|---|---|---|---|---|---|
| **A** | **Boucle d'agent** (phase 3) : interface `LLM`, backend « compatible » (Ollama), boucle (≤ 2 outils par tour), prompt système, sortie structurée fr/darija, sous-agent juridique, CLI `python -m sawti.cli`. `ClaudeLLM` plus tard. | `api/sawti/agent/` (sauf `verifier.py`, `safety.py`), `api/sawti/cli.py` | ✅ fait (phase 3) | contrats B (§5.2, §5.3) | non (Ollama) | |
| **B** | **Vérificateur et sécurité** (phase 3) : `verifier.py` (4 contrôles du §3.8), `safety.py` (phrase d'urgence, « efface tout »), tests | `api/sawti/agent/verifier.py`, `api/sawti/agent/safety.py`, `tests/test_verifier.py`, `tests/test_safety.py` | ✅ fait (avec le lot A) | rien | non | |
| **C** | **Voix** (phase 4, côté serveur) : `asr.py` (LinTO via Vosk), `vad.py` (Silero), `tts/` (edge, silma), clip d'attente, `scripts/download_models.sh`, `metrics.py` | `api/sawti/voice/`, `api/sawti/metrics.py`, `scripts/download_models.sh` | maintenant (testable sur fichiers WAV) | contrat §5.5 | non | |
| **D** | **Front** (phases 4 et 6) : `Phone.tsx` (micro, raccrocher, touches 1/2/3/0), `AgentPanel.tsx`, `Dashboard.tsx` | `web/` | ✅ fait (phase 6 ; `Phone.tsx` en phase 4) | contrats §5.4, §5.6 | non | |
| **E** | **Statistiques** (phase 6, côté serveur) : événements anonymes, agrégats quotidiens, masquage des cases < 5, `GET /api/stats/agregats`, `scripts/seed_demo.py` | `api/sawti/stats/`, `scripts/seed_demo.py` | ✅ fait (phase 6) | contrat §5.6 | non | |
| **F** | **Contenu et évaluations** (phases 1 et 5) : 20 conversations-types en darija avec droits attendus, relecture de la darija des fiches et du glossaire, extension aux 13 droits | `content/`, `evals/conversations/` | maintenant, **sans coder** | rien | non | |
| **G** | **Recherche et documents** (phase 7) : `mcp-recherche` (liste blanche), `mcp-documents` (vision sur courriers fictifs), file « questions sans fiche » | `mcp_servers/recherche/`, `mcp_servers/documents/`, `api/sawti/documents.py` | ✅ fait (phase 7) | §5.7 | non (Ollama : `qwen3.5:4b` sait lire les images) ; Groq `qwen/qwen3.8-27b` testé | |
| **H** | **Conformité** (phase 8) : consentement oral horodaté, purge à 24 h, rôles et rôle SQL `stats` sans accès à `dossier`, journal des accès, dossier INPDP | `api/sawti/dossier/`, `api/sawti/acces.py`, `docs/CONFORMITE_INPDP.md` | ✅ fait (phase 8) | A, E | non | |

**Ensuite**, une fois le lot A fini : **intégration voix** (`WS /ws/call`, lots A + C + D), `run_evals.py` (lots A + F), agent « démarches » (phase 9).

**Si on est moins de 8 :** regrouper B avec A, E avec D, H avec E, et garder C, F et G séparés. Le lot F convient bien à quelqu'un qui ne code pas.

---

## 5. Contrats entre les lots (à figer ensemble avant de commencer)

Ce sont des **propositions**. Une fois validées, on les écrit en code (modèles Pydantic et types TypeScript) dans une première PR commune, avant que chacun parte sur sa branche.

### 5.1 Sortie de l'orchestrateur, à chaque tour (PLAN §3.5)

```python
class ReponseAgent(BaseModel):
    compris_fr: str
    reponse_fr: str
    reponse_darija: str  # la seule chose qu'elle entend
    type: Literal["question", "confirmation", "information", "fin"]
```

### 5.2 Vérificateur (✅ écrit en phase 3)

```python
# api/sawti/agent/verifier.py
class Verdict(BaseModel):
    accepte: bool
    motifs: list[str]  # ex. "nombre « 300 » absent des résultats d'outils et de ses propos"


class Verificateur:
    def __init__(self, catalogue: Catalogue, max_caracteres: int = 400): ...
    def verifier(
        self,
        reponse: ReponseAgent,
        resultats_outils: list,
        propos_utilisatrice=(),
        resultats_du_tour=(),
    ) -> Verdict: ...
```

Contrôle 5 (phase 7) : si un résultat **de ce tour** porte `source_non_validee`, la réponse doit dire « pas encore vérifié » en français et en darija (formules dans `content/recherche.yaml`) et proposer الإعانة العدلية, sauf si le moteur l'a jugée non éligible. `reponse_fr` doit aussi être écrite en français.

`resultats_outils` contient les sorties JSON brutes des outils appelés pendant la session ; `propos_utilisatrice` ses messages, pour qu'elle puisse confirmer ses propres chiffres. Limite connue : il contrôle QUEL droit est cité (et refuse un droit jugé non éligible), pas ce que la phrase en affirme ; un nombre écrit en lettres n'est pas contrôlé.

### 5.3 Contrôle de sécurité (✅ écrit en phase 3, appelé avant le LLM)

```python
# api/sawti/agent/safety.py
Alerte = Literal["urgence", "effacer"] | None


class ControleSecurite:  # expressions « efface tout » : content/securite.yaml
    def __init__(self, config: ConfigSecurite, secret: str): ...
    def controler(self, texte: str, empreinte_phrase_urgence: str | None = None) -> Alerte: ...


def empreinte_phrase(phrase: str, secret: str) -> str: ...  # stockée à l'inscription
```

### 5.4 WebSocket `WS /ws/call` (lots A, C et D)

Du navigateur vers le serveur : trames **binaires** en PCM 16 bits, 16 kHz, mono, plus ces messages JSON :

```json
{"type": "texte", "texte": "..."}            // saisie de secours au clavier
{"type": "touche", "valeur": "1"}            // 1, 2, 3 ou 0
{"type": "raccrocher"}
{"type": "document", "image_id": "..."}      // photo déjà déposée par POST /api/documents (phase 7)
```

Du serveur vers le navigateur : trames **binaires** contenant l'audio de Dalila (format défini par le lot C), plus ces messages JSON :

```json
{"type": "transcription", "texte": "...", "final": true}
{"type": "reponse", "darija": "...", "fr": "...", "nature": "question", "compris_fr": "...", "alerte": null, "repli": false}
// alerte : "urgence" | "effacer" | null (réponse fixe, sans LLM) ; repli : deux refus du vérificateur
{"type": "outil", "nom": "chercher_droits", "duree_ms": 12, "resume": "..."}
{"type": "verificateur", "accepte": false, "motifs": ["..."]}
{"type": "latences", "etapes": {"asr": 800, "securite": 2, "agent": 1200, "verificateur": 8, "tts": 400}}
{"type": "etat", "valeur": "ecoute" }        // ecoute | reflechit | parle | fin
```

Phase 8 : tant qu'elle n'a pas accepté la version courante de `content/consentement.yaml`, le serveur envoie au décroché le texte de consentement (un message `reponse`, `compris_fr` = `"(consentement)"`) au lieu de l'accueil. Ses réponses sont comprises par le code (oui/non, touches 1/2), sans LLM ; l'urgence et « efface tout » restent détectés avant. Une photo envoyée avant le consentement est effacée tout de suite.

### 5.5 Voix (lot C)

```python
class ASR(Protocol):
    def flux(
        self, audio: AsyncIterator[bytes]
    ) -> AsyncIterator[Transcription]: ...  # partiel et final


class TTS(Protocol):
    def parler(self, texte: str) -> AsyncIterator[bytes]: ...  # phrase par phrase
```

Le choix entre `edge`, `silma` et `azure` se fait par `SAWTI_TTS_BACKEND`, sans changer le code.

### 5.6 Statistiques (lots D et E)

✅ écrit en phase 6 (`api/sawti/stats/`, réglages dans `content/stats.yaml`).

Événement : `type`, `droit_id`, `gouvernorat`, `tranche_age`, `jour`, **sans aucune clé vers `dossier`** (ni téléphone, ni session, ni heure, ni texte). Types : `appel`, `droit_eligible`, `urgence`, `transfert_humain`, `effacement`. Chaque fait compte une fois par appel. Collectés par la passerelle voix (`voice/services.py`), pas par la boucle d'agent : les évaluations ne polluent pas les statistiques.

`GET /api/stats/agregats?du=AAAA-MM-JJ&au=AAAA-MM-JJ` (défaut : 30 derniers jours, 366 jours au plus) renvoie :

```json
{"du": "...", "au": "...", "seuil_masquage": 5, "types": {"appel": "Appels"}, "droits": {"aide_judiciaire": "Aide judiciaire…"},
 "totaux": [{"type": "appel", "nombre": 1797}],
 "par_jour": [{"jour": "2026-12-01", "type": "appel", "nombre": null}],
 "par_droit": [{"droit_id": "aide_judiciaire", "nombre": 804}],
 "par_gouvernorat": [{"gouvernorat": "tunis", "type": "urgence", "nombre": null}],
 "par_tranche_age": [{"tranche_age": "30_44", "type": "droit_eligible", "nombre": 346}]}
```

Toute case inférieure à 5 vaut `null` (« masqué »). Masquage secondaire : si une seule case d'un groupe est masquée, la plus petite autre l'est aussi (sinon on la retrouve par soustraction du total). Rôles `ministere` ou `admin` (en-tête `Authorization: Bearer …`, phase 8) ; lecture sous le rôle SQL `sawti_stats_lecture`, sans droit sur `dossier`.

`GET /api/stats/questions-sans-fiche?du=…&au=…` (phase 7) : `{"du", "au", "questions": [{"question_fr", "nombre", "dernier_jour"}]}`, les questions que l'agent a cherchées sur les sites officiels (reformulées en français, acceptées par `mcp-recherche`, donc sans numéro ni e-mail). File des juristes, affichée sous l'écran ministère. Rôles `juriste` ou `admin`.

### 5.7 Recherche et documents (lot G)

✅ écrit en phase 7.

- `chercher_sources_officielles(question)` → `{"statut": "trouve" | "rien", "sources": [{"titre", "url", "nom_site", "extrait"}], "source_non_validee", "avertissement": {"fr", "darija"}, "index_du"}`. Refus si la question contient un numéro (8 chiffres ou plus), un e-mail ou +216. Aucune requête réseau à la question : index local `data/index_sources.json` construit par `py -3.12 scripts/indexer_sources.py` (domaines de `content/sites_officiels.yaml` seulement, robots.txt respecté).
- `POST /api/documents` (corps = l'image brute, PNG ou JPEG, 8 Mo au plus) → `201 {"image_id"}` ; `413` trop lourde ; `415` autre format. Les métadonnées (EXIF, GPS, textes PNG) sont retirées avant stockage, les photos sont effacées après `SAWTI_DOCUMENTS_RETENTION_H` heures.
- `analyser_document(image_id)` (l'identifiant est injecté par le code, jamais choisi par le LLM ; l'outil n'est proposé au LLM qu'après l'envoi d'une photo) → `{"lisible", "type_document" (id de content/documents/types.yaml ou "inconnu"), "nom_fr", "nom_darija", "explication": {"fr", "darija"}, "dates": [{"date", "role", "jours_restants"}], "urgent", "raison_urgence", "droits_lies": [...], "avertissement"}`. Le modèle de vision ne renvoie que le type (liste fermée) et les dates ; l'explication vient du contenu, l'urgence est calculée par le code, aucun nom ni texte libre ne sort de l'outil.

### 5.8 Accès au dossier et rôles (lot H)

✅ écrit en phase 8 (`api/sawti/acces.py`, `api/sawti/dossier/routes.py`, migration `0002`).

- Personnel : `Authorization: Bearer <jeton>`, un jeton par rôle dans `.env` (`SAWTI_JETON_RELAIS`, `_JURISTE`, `_MINISTERE`, `_ADMIN`). Jeton absent ou faux : `401` ; rôle non autorisé : `403` ; rôle sans jeton configuré : fermé.
- `GET /api/me/dossier`, en-têtes `X-Telephone` et `X-Code` (jamais dans l'URL) → `{"situation": {...}, "droits": [{"droit_id", "statut", "regle_version"}], "rappels": [{"date", "motif", "etat"}], "consentement": {"version_texte", "horodatage"} | null}`. `401` numéro inconnu ou code faux (même réponse), `429` après `SAWTI_CODE_ESSAIS_MAX` essais faux (blocage `SAWTI_CODE_BLOCAGE_MIN` minutes). Aucun jeton du personnel n'ouvre un dossier.
- `GET /api/admin/journal?limite=200` (admin) → `[{"action", "role", "cible", "horodatage"}]`. Actions : `lecture_dossier`, `echec_code` (cible = id du dossier), `effacement_dossier` (sans cible), `purge_textes_asr`. Aucun contenu.
- Code à 4 chiffres : pas encore d'inscription à la voix ; en démo, `/code 1234` dans la CLI.

---

## 6. Questions ouvertes (à qui ?)

- Quel juriste ou quelle association relit les fiches et fournit les articles officiels ? (lot F)
- Qui relit la darija ? Il faut des locutrices de plusieurs régions. (lot F)
- Licence exacte de silma-tts-derja, à vérifier sur Hugging Face. (lot C)
- Quel modèle pour la démo : `qwen3.5:4b` local, une API gratuite (Groq, Gemini) ou Claude avec des crédits du hackathon ? Décision sur les chiffres de la phase 5. (lots A et F)
- Peut-on obtenir des crédits API (Anthropic ou autre) auprès des organisateurs du hackathon ? (tous)
- Le numéro 1899 et son libellé sont à confirmer avec le ministère. (lot H)
- Durées de conservation du journal des accès, des questions sans fiche, et délai d'inactivité avant suppression d'un dossier : à fixer avec l'INPDP (lot H, voir CONFORMITE_INPDP.md §7).

---

## 7. Tableau de suivi (à tenir à jour)

| Lot | Responsable | Branche | État | PR |
|---|---|---|---|---|
| A | | | | |
| B | | | | |
| C | | | | |
| D | | | | |
| E | | | | |
| F | | | | |
| G | | | | |
| H | | | | |
