# Sécurité et confidentialité : failles connues et décisions à prendre

État au 2026-12-13, branche `amelioration/audit-juridique`. Rien ici n'est corrigé : ce document
décrit, preuves à l'appui (tests `xfail(strict=True)`), ce qui manque, et propose une conception.
Une décision humaine est nécessaire avant toute implémentation.

## 1. Accès au dossier : un numéro de téléphone n'est pas une preuve d'identité

### Ce que fait le code aujourd'hui

1. Le navigateur ouvre `GET /ws/call?telephone=…` (`api/sawti/voice/appel.py`, fonction `appel`).
   Le paramètre est lu **tel quel** dans l'URL ; à défaut, le numéro fictif `TELEPHONE_DEMO`.
   Aucune authentification, aucun jeton, aucune vérification d'origine.
2. `SessionAppel.executer` appelle `RepondeurAgent.ouvrir(telephone, "web")`, puis
   `Agent.nouvelle_session`, puis `DossierService.ouvrir_session(telephone)`.
3. `ouvrir_session` calcule `hmac_telephone(telephone)` et **reprend l'utilisatrice existante**
   qui a cette empreinte (`mcp_servers/dossier/service.py`). La nouvelle session lit donc sa
   situation (statut marital, enfants, jugement, pension…), via `chercher_droits` et le LLM.
4. Le code à 4 chiffres prévu par le plan (PLAN §« téléphone partagé ») existe
   (`sawti/dossier/crypto.py` : `hacher_code`, `verifier_code` ; colonne `utilisatrice.code_hash`)
   mais **n'est jamais demandé** à l'ouverture d'une session.

**Frontière d'autorisation réelle** : il n'y en a pas entre le client WebSocket et le dossier.
Tout ce qui est en aval (MCP, `session_id` injecté, chiffrement des colonnes) protège bien le
dossier *contre le LLM* et *entre sessions différentes*, mais la session elle-même est ouverte
pour quiconque connaît (ou devine) un numéro.

### Démonstration

- `tests/test_securite_acces.py::test_un_numero_dans_lurl_ne_suffit_pas_a_ouvrir_un_dossier` :
  un client qui passe le numéro d'une autre ouvre le dossier de ce numéro.
- `tests/test_securite_acces.py::test_un_second_appelant_ne_lit_pas_la_situation_dune_autre` :
  une seconde session avec le même numéro lit `{'statut_marital': 'divorcee'}` de la première.

Les deux tests affirment la propriété sûre et sont `xfail(strict=True)` : ils échouent sur leur
assertion aujourd'hui ; corriger la faille les fera passer et obligera à retirer le marqueur.

### Gravité

Démo : données **fictives** uniquement (loi 2004-63), risque faible. Pilote avec de vraies
femmes : **bloquant**. Une personne violente qui connaît le numéro de sa femme pourrait lire
ce qu'elle a confié (divorce, pension, violences, rappels programmés).

### Approches possibles

| Approche | Preuve apportée | Limites |
|---|---|---|
| Numéro fourni par le navigateur (actuel) | aucune | à proscrire hors démo |
| Identifiant d'appelant transmis par l'opérateur (trunk SIP → Asterisk, en-tête `P-Asserted-Identity`), lu **côté serveur** par l'adaptateur `voice/gateway_sip.py` (PLAN phase 10) | l'opérateur a acheminé l'appel depuis cette ligne | téléphone partagé ou pris par un proche ; usurpation possible si le trunk n'est pas privé |
| Code à 4 chiffres (déjà prévu, haché avec poivre) demandé au clavier avant de rouvrir un dossier existant | elle connaît le code | à 4 chiffres, il faut limiter les essais (verrouillage, délai) ; oubli du code |
| Rappel sortant (« code court + rappel », PLAN) : Dalila rappelle le numéro | la ligne répond | même limite du téléphone partagé |
| Jeton signé de courte durée délivré par le serveur (web, démo) | le navigateur a obtenu le jeton | ne prouve pas l'identité de la femme |

### Conception proposée (à valider)

1. **Ne jamais accepter le numéro du client** en dehors du mode démo. Un réglage explicite
   (`SAWTI_DEMO_NUMERO_CLIENT=true`, faux par défaut) garderait la page « téléphone » actuelle
   pour les démos ; sinon `/ws/call` ignore `telephone` et crée une identité **éphémère**
   (aucune reprise de dossier).
2. **Pilote téléphonique** : le numéro vient **uniquement** de l'adaptateur SIP côté serveur,
   derrière un trunk privé de l'opérateur (réseau non joignable depuis Internet, IP filtrées).
3. **Reprise d'un dossier existant** : seulement après le code à 4 chiffres (`verifier_code`),
   avec 3 essais puis blocage temporaire, journalisé sans le code. Sans code ou code oublié :
   nouvelle conversation sans l'ancien dossier, et proposition d'un rappel humain.
4. Tests : remplacer les `xfail` par des tests verts de ces trois règles.

Ce qui manque pour décider : l'opérateur et le mode d'intégration (PLAN §décisions, point 9),
la politique en cas d'oubli du code, et l'avis d'une association sur le risque du téléphone
partagé.

### Application mobile (`/appli/`) : appareil + code

L'application des femmes n'utilise **pas** le numéro dans l'URL. Elle repose sur deux preuves :

- **ce téléphone** : un identifiant d'appareil tiré par le serveur (256 bits), envoyé au premier
  appel et gardé dans l'application. Il remplace le numéro (`appareil:…`, HMAC comme un numéro) ;
- **ce qu'elle sait** : un code à 4 chiffres qu'elle choisit après l'appel (`POST /api/appli/code`,
  refusé si le dossier a déjà un code). Mêmes essais limités et même blocage que `/api/me/dossier`.

Reprendre un appel : le code donne un ticket à usage unique d'une minute (`POST /api/appli/ticket`),
passé au WebSocket (`/ws/call?ticket=…`) ; le code n'apparaît jamais dans une URL. Sans code, chaque
appel part d'un dossier neuf : rien n'est relu d'un appel à l'autre. Code oublié : elle repart de
zéro. Le téléphone ne garde ni conversation, ni photo, ni code ; « امسحي كل شي » efface le dossier
et l'identifiant. Tests : `tests/test_appli.py`.

Limites assumées : 4 chiffres seulement (essais limités) ; quelqu'un qui a le téléphone ET le code
ouvre le dossier ; l'identifiant vit dans le stockage du navigateur. La page de démo de l'équipe
garde le numéro FICTIF (`TELEPHONE_DEMO`), d'où les deux tests `xfail` ci-dessus.

## 2. Ce qui part chez le fournisseur du LLM (Groq)

Aujourd'hui, **tout** ce qu'elle dit (transcription Whisper) part tel quel au LLM, avec
l'historique de la conversation et les résultats d'outils (dont sa situation confirmée,
envoyée à `chercher_droits` puis montrée au modèle). Rien n'est masqué ni anonymisé.

- Démonstration : `tests/test_agent_loop.py::test_donnees_personnelles_dites_ne_partent_pas_au_llm`
  (`xfail(strict=True)`) : un numéro qu'elle dicte se retrouve dans les messages envoyés.
- Ce qui est déjà vrai : le LLM ne voit ni `session_id`, ni `lire_situation`, ni
  `effacer_dossier` ; la recherche officielle refuse une question contenant un numéro ou une
  adresse e-mail ; les journaux ne contiennent pas ses propos.
- Le plan l'assume pour la démo (**données fictives uniquement**) et prévoit, en production, un
  modèle ouvert hébergé en Tunisie (`LLM.chat()` inchangée).

Options, à décider : (a) garder Groq pour la démo seulement, données fictives (actuel) ;
(b) masquer avant envoi les numéros, e-mails et identifiants reconnaissables par motif (utile mais
partiel : les noms et lieux dits en darija passent) ; (c) modèle local ou hébergé en Tunisie
pour toute donnée réelle. **Aucune donnée réelle ne doit passer par Groq** tant que (c) n'est pas
en place.

## 3. Autres points vérifiés

- SQL : uniquement l'ORM SQLAlchemy (requêtes paramétrées), aucune requête construite à la main.
- `session_id` et `image_id` : injectés par la boucle d'agent, absents des schémas montrés au LLM
  (`test_le_llm_ne_voit_ni_session_ni_situation`).
- Urgence et « efface tout » : détectés par le code avant tout appel au LLM
  (`test_urgence_sans_llm`, `test_efface_tout_sans_llm`).
- Endpoints sans authentification : `/ws/call`, `POST /api/documents`, `GET /api/stats/*`
  (statistiques agrégées et masquées sous 5). À traiter avec le point 1.
