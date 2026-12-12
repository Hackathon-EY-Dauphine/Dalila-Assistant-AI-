# Sawti : dossier de conformité (loi organique 2004-63, INPDP)

> **Statut : démonstration, données fictives uniquement.** Aucune donnée réelle ne doit entrer dans Sawti
> avant la déclaration et l'autorisation de l'INPDP (PLAN_SAWTI.md, point 10 du §9). Ce document prépare
> ce dossier. Il décrit ce que le code fait **aujourd'hui** et liste les écarts à combler (§7).
> À relire par un juriste.

Sawti traite des données **sensibles** : situation familiale, violences, santé et revenus de femmes
vulnérables. Les principes retenus sont les suivants :
- collecter le minimum ;
- ne rien garder sans consentement ;
- pouvoir tout effacer d'une phrase ;
- ne jamais rendre lisible un dossier individuel au personnel ni au ministère.

---

## 1. Registre des traitements

| # | Traitement | Finalité | Données | Base | Destinataires | Conservation |
|---|---|---|---|---|---|---|
| T1 | Appel vocal | Comprendre sa demande | Voix (flux), texte reconnu | Consentement oral (T3) | Aucun : traité en mémoire | Voix **jamais écrite sur disque**. Texte reconnu : en mémoire le temps de l'appel ; s'il est un jour gardé en base (`dossier.tour`), vidé à 24 h |
| T2 | Dossier | L'aider dans ses démarches (droits, rappels, passage à une personne) | Situation (statut marital, enfants, revenus…), droits trouvés, rappels, transferts | Consentement oral | Elle seule (numéro + code) ; l'agent pendant l'appel | Jusqu'à « efface tout » (durée maximale d'inactivité : **à fixer**, §7) |
| T3 | Consentement | Prouver l'accord et la version du texte lu | Version du texte, horodatage | Obligation de preuve | Admin (journal) | Durée de vie du dossier ; effacé avec lui |
| T4 | Photos de courriers | Expliquer un jugement ou une convocation | Image (métadonnées GPS/EXIF retirées), type et dates lus | Consentement oral | Modèle de vision | **24 h**, puis effacée ; tout de suite si « efface tout » |
| T5 | Statistiques | Piloter la politique publique | Type d'événement, droit, gouvernorat, tranche d'âge, jour (**aucune clé vers le dossier**) | Intérêt public, données anonymes | Ministère, admin | Sans limite (anonymes), cases < 5 masquées |
| T6 | Questions sans fiche | Compléter le catalogue juridique | Question reformulée en français par l'agent, jour | Intérêt public | Juristes, admin | **À fixer** (§7) ; numéros, e-mails et +216 refusés à l'entrée |
| T7 | Journal des accès | Contrôler qui lit quoi | Action, rôle, identifiant du dossier lu, horodatage (**aucun contenu**) | Sécurité | Admin | **À fixer** (§7) ; pour un effacement : aucune cible |
| T8 | Numéro de téléphone | Retrouver son dossier | Empreinte HMAC-SHA256 seulement | Consentement oral | Personne (non réversible sans le secret) | Durée de vie du dossier |

## 2. Flux de données

```mermaid
flowchart LR
  T[Téléphone / navigateur] -- voix PCM, texte, photo --> API[API Sawti]
  API -- voix --> ASR[ASR LinTO, local]
  API -- texte --> S{Contrôle de sécurité<br/>code, avant tout LLM}
  S -- urgence / efface tout --> D[(PostgreSQL<br/>schéma dossier, chiffré)]
  S --> C{Consentement<br/>code, sans LLM}
  C --> AG[Agent LLM]
  AG -- outils MCP --> MCP[mcp-dossier, mcp-droits,<br/>mcp-recherche, mcp-documents]
  MCP --> D
  AG -- réponse darija --> TTS[Synthèse vocale]
  API -- événements anonymes --> ST[(schéma stats)]
  ST -- rôle SQL sawti_stats_lecture --> M[Écran ministère]
```

**Démo, à cause des services externes : données fictives seulement.** Trois services hors de Tunisie reçoivent
des données pendant la démo :
- le fournisseur du LLM (Groq, ou Claude plus tard) reçoit le texte de l'échange et les résultats des outils ;
- edge-tts (Microsoft) reçoit les réponses de Sawti en darija ;
- le modèle de vision (Groq) reçoit la photo.

**Production : aucun transfert à l'étranger.** LLM, ASR, TTS et vision tournent dans des conteneurs hébergés en
Tunisie, et le réseau sortant est bloqué. L'interface `LLM.chat()` ne change pas.

## 3. Durées de conservation (réglages)

| Donnée | Durée | Réglage | Mécanisme |
|---|---|---|---|
| Voix | 0 (jamais sur disque) | — | Flux en mémoire uniquement |
| Texte reconnu gardé en base | 24 h | `SAWTI_AUDIO_RETENTION_HOURS` | Purge horaire (`api/sawti/dossier/purge.py`), aussi `py -3.12 -m sawti.dossier.purge` |
| Photos | 24 h | `SAWTI_DOCUMENTS_RETENTION_H` | Purge horaire et à chaque dépôt ; effacement immédiat par « efface tout » |
| Dossier | jusqu'à « efface tout » | — | Suppression en cascade de toutes les tables `dossier` |
| Statistiques | sans limite | — | Anonymes par construction |

## 4. Droits des personnes

| Droit | Comment |
|---|---|
| Information | Texte de consentement lu au premier appel (`content/consentement.yaml`, versionné) : ce qui est gardé, la voix n'est pas gardée, « efface tout » |
| Consentement / opposition | « Oui » ou touche 1 : horodaté avec la version. « Non » ou touche 2 : rien n'est gardé, la session ouverte est effacée. Nouvelle version du texte = nouvelle demande |
| Accès | `GET /api/me/dossier` avec son numéro et son code à 4 chiffres |
| Rectification | Elle le dit à Sawti : `enregistrer_situation` remplace la valeur |
| Effacement | Elle dit « efface tout » (ou « امسح كل شي ») : détecté par le code, avant le LLM, même avant le consentement. Toutes les tables du dossier et les photos de l'appel sont effacées. Le journal garde « un dossier a été effacé », sans dire lequel |

## 5. Mesures de sécurité

**Données**
- Colonnes sensibles chiffrées (AES-256-GCM). Chaque chiffré est lié à sa ligne : une valeur recopiée ailleurs
  ne se déchiffre plus.
- Numéro de téléphone gardé en empreinte HMAC seulement.
- Code à 4 chiffres haché avec scrypt (sel et poivre). Blocage pendant 15 min après 5 essais faux. Même réponse
  pour un numéro inconnu et pour un code faux.

**Accès**
- Accès du personnel par rôle (`api/sawti/acces.py`), avec un jeton par rôle :
  - relais ;
  - juriste : questions sans fiche ;
  - ministère : agrégats ;
  - admin : en plus, le journal.
- **Aucun rôle du personnel n'ouvre un dossier.** Un test échoue si une route est ajoutée sans être classée.
- L'écran ministère lit sous le rôle SQL `sawti_stats_lecture`, qui n'a aucun droit sur le schéma `dossier`.
- Chaque lecture de dossier et chaque échec de code sont journalisés (`dossier.journal_audit`).

**Agent**
- Phrase d'urgence et « efface tout » sont détectées par le code, avant tout LLM.
- Un vérificateur déterministe bloque toute affirmation juridique sans source.
- `session_id` et `image_id` sont injectés par le code, jamais choisis par le LLM.
- Recherche officielle : les questions contenant un numéro, un e-mail ou +216 sont refusées. L'index est local,
  aucune requête n'est faite à la question.

**Tests** : `tests/test_safety.py`, `tests/test_tools.py`, `tests/test_documents.py`, `tests/test_recherche.py`.

## 6. Rôles

| Rôle | Accès | Comment |
|---|---|---|
| Utilisatrice | Son dossier | Numéro + code (`GET /api/me/dossier`) |
| Agente relais | (à venir) transferts à traiter | Jeton `SAWTI_JETON_RELAIS` |
| Juriste | Questions sans fiche | Jeton `SAWTI_JETON_JURISTE` |
| Ministère | Agrégats anonymes | Jeton `SAWTI_JETON_MINISTERE` + rôle SQL |
| Admin | Agrégats, questions, journal des accès | Jeton `SAWTI_JETON_ADMIN` |

## 7. Écarts connus, à combler avant toute donnée réelle

1. **Déclaration et autorisation INPDP** (données sensibles).
2. **Services hors de Tunisie** pendant la démo (LLM, edge-tts, vision). Il faut tout faire tourner en local.
3. **TLS** : pas encore dans `docker-compose.yml`. Il faut un proxy TLS devant l'API et le front, et un disque
   chiffré.
4. **Jetons statiques** du personnel : à remplacer par le SSO de l'administration, avec des comptes nominatifs.
   Le journal dirait alors qui, et pas seulement quel rôle.
5. **Durées à fixer** avec l'INPDP :
   - inactivité avant suppression d'un dossier ;
   - conservation du journal des accès ;
   - conservation des questions sans fiche.

   Aucune purge n'existe encore pour ces trois cas.
6. **Clip audio du consentement** : le plan prévoit de garder le clip (seul audio conservé). La démo ne garde
   que la version et l'horodatage (`audio_ref` vide). À trancher avec l'INPDP.
7. **Inscription vocale** : le choix du code à 4 chiffres et de la phrase d'urgence n'existe pas encore à la
   voix. On ne peut le faire que par la CLI (`/code 1234`, `--phrase-urgence`). L'empreinte de la phrase
   d'urgence n'est pas encore gardée en base.
8. **Rôle relais** : aucune route encore (file des transferts).
9. **Urgence avant consentement** : un transfert d'urgence est enregistré même sans consentement. C'est un choix
   d'intérêt vital, à valider.
