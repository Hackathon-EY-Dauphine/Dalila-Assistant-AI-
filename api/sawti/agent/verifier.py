"""Vérificateur déterministe (PLAN §3.8) : du code, pas un LLM, appliqué avant la voix.

Quatre contrôles, sur ``reponse_fr`` et ``reponse_darija`` :
1. Sources : chaque nombre (montant, date, durée, article) et chaque nom de droit doit
   venir d'un résultat d'outil de la session. Exception : les nombres qu'ELLE a dits,
   pour pouvoir les lui faire confirmer (« il ne paie plus depuis 8 mois, c'est ça ? »).
   Les nombres en lettres (« زوز », « huit ») sont lus comme des chiffres
   (content/nombres_en_lettres.yaml), et tout nombre dit en darija doit aussi être dans
   ``reponse_fr`` : c'est le français que le vérificateur et les juristes lisent.
2. Aucune formule de promesse (content/promesses_interdites.yaml).
3. Une seule question, réponse courte.
4. Darija : aucune lettre latine, aucun mot français transcrit, termes techniques du
   glossaire.
5. Réponse prudente (PLAN §3.6, niveau 3) : si un outil de CE tour a renvoyé une source non
   validée (``source_non_validee`` : recherche sur les sites officiels, ou article de loi
   importé que nul juriste n'a encore relu), la réponse doit dire
   que l'information n'est pas vérifiée (fr et darija) et proposer l'aide judiciaire
   (content/recherche.yaml). La prudence SUIT la source dans toute la session : une réponse
   d'un tour suivant qui cite un article non relu, ou une page trouvée par la recherche,
   doit rester prudente.
6. Articles cités : chaque « article N » / « الفصل N » doit avoir été renvoyé par un outil
   pendant la session (et appartenir au texte de loi nommé, s'il est nommé). Les nombres
   d'un article ne servent de preuve que si la réponse cite CET article : un nombre lu dans
   l'article A ne justifie pas une phrase sur l'article B.

Limite assumée : ce sont des contrôles de forme et de provenance. Le vérificateur ne sait pas
si la phrase dit bien ce que dit l'article : seule la relecture d'un juriste le garantit.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from typing import Any

from mcp_servers.rules import Catalogue
from mcp_servers.rules.texte import (
    contient_latin,
    en_chiffres,
    jetons,
    termes_de_recherche,
    trouver_expressions,
)
from sawti.agent.schemas import ReponseAgent, Verdict

_ARABE = re.compile(r"[\u0600-\u06FF]")
_LATIN_LETTRES = re.compile(r"[A-Za-zÀ-ÿ]")

MAX_CARACTERES_DEFAUT = 400

_CHIFFRES = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
_NOMBRE = re.compile(r"\d+(?:[.,]\d+)?")
# Champs techniques des résultats d'outils : identifiants, pas des faits à citer.
_CHAMPS_IGNORES = {"id", "session_id", "rappel_id", "transfert_id"}


def nombres(texte: str) -> set[str]:
    """Nombres d'un texte, chiffres arabes ou latins, sous forme normalisée (« 8 », « 1,5 »)."""
    out = set()
    for m in _NOMBRE.findall(texte.translate(_CHIFFRES)):
        m = m.replace(",", ".")
        out.add(m if "." in m else str(int(m)))
    return out


# « article 56 », « articles 54 et 55 bis », « article premier » ; « الفصل 56 », « الفصول 54 و55 ».
_SUFFIXE = r"(?:\s*(?:bis|ter|quater|quinquies))?"
_ARTICLES_FR = re.compile(
    rf"\barticles?\s+((?:premier|1er|\d+){_SUFFIXE}(?:\s*(?:,|et)\s*\d+{_SUFFIXE})*)",
    re.IGNORECASE,
)
# Pas de lettre arabe juste avant : « انفصلت 3 سنين » n'est pas une citation.
_ARTICLES_AR = re.compile(r"(?<![\u0621-\u064A])(?:[وب]?ال)?فصو?ل\s*(\d+(?:\s*(?:و|،|,)\s*\d+)*)")
_NUMERO = re.compile(rf"(premier|1er|\d+){_SUFFIXE}", re.IGNORECASE)


def _cle_article(numero: str) -> str:
    """« 53 bis » -> « 53bis », « premier » -> « 1 »."""
    n = "".join(numero.lower().split())
    return "1" if n in ("premier", "1er") else n


def articles_cites(texte: str) -> set[str]:
    """Numéros d'articles cités dans un texte français ou darija (« 56 », « 53bis »)."""
    cles: set[str] = set()
    for m in _ARTICLES_FR.finditer(texte):
        cles |= {_cle_article(n.group(0)) for n in _NUMERO.finditer(m.group(1))}
    for m in _ARTICLES_AR.finditer(texte.translate(_CHIFFRES)):
        cles |= set(re.findall(r"\d+", m.group(1)))
    return cles


def _est_article(valeur: Any) -> bool:
    return isinstance(valeur, dict) and isinstance(valeur.get("reference"), str)


def _articles_renvoyes(resultats: Iterable[Any]) -> dict[str, list[tuple[dict[str, Any], bool]]]:
    """Articles renvoyés pendant la session : numéro -> [(article, non_valide)].

    Un article est « non validé » s'il porte a_valider, ou si le résultat qui l'a renvoyé
    porte source_non_validee."""
    trouves: dict[str, list[tuple[dict[str, Any], bool]]] = {}

    def parcourir(v: Any, non_valide: bool) -> None:
        if isinstance(v, dict):
            non_valide = non_valide or v.get("source_non_validee") is True
            if _est_article(v):
                m = _ARTICLES_FR.search(v["reference"])
                if m:
                    cle = _cle_article(m.group(1))
                    flag = non_valide or v.get("a_valider") is True
                    trouves.setdefault(cle, []).append((v, flag))
                return
            for x in v.values():
                parcourir(x, non_valide)
        elif isinstance(v, list | tuple):
            for x in v:
                parcourir(x, non_valide)

    for r in resultats:
        parcourir(r, False)
    return trouves


def _sources_non_validees(resultats: Iterable[Any]) -> list[dict[str, Any]]:
    """Pages officielles (url, nom_site) renvoyées par une recherche non validée."""
    return [
        s
        for r in resultats
        if isinstance(r, dict) and r.get("source_non_validee") is True
        for s in r.get("sources") or []
        if isinstance(s, dict)
    ]


def _feuilles(valeur: Any, cle: str | None = None) -> Iterator[str]:
    """Valeurs des résultats d'outils, SAUF les articles de loi (contrôlés article par article)."""
    if cle in _CHAMPS_IGNORES or _est_article(valeur):
        return
    if isinstance(valeur, dict):
        for k, v in valeur.items():
            yield from _feuilles(v, k)
    elif isinstance(valeur, list | tuple):
        for v in valeur:
            yield from _feuilles(v, cle)
    elif isinstance(valeur, bool):
        return
    elif valeur is not None:
        yield str(valeur)


def _droits_renvoyes(resultats: Iterable[Any]) -> dict[str, str | None]:
    """Droits renvoyés par les outils, avec leur DERNIER statut connu (None si aucun statut,
    ex. lire_fiche)."""
    statuts: dict[str, str | None] = {}

    def parcourir(v: Any) -> None:
        if isinstance(v, dict):
            droit_id = v.get("droit_id")
            if isinstance(droit_id, str):
                statut = v.get("statut")
                if isinstance(statut, str):
                    statuts[droit_id] = statut
                else:
                    statuts.setdefault(droit_id, None)
            for x in v.values():
                parcourir(x)
        elif isinstance(v, list | tuple):
            for x in v:
                parcourir(x)

    for r in resultats:
        parcourir(r)
    return statuts


def _contient_terme(texte: str, terme: str) -> bool:
    return termes_de_recherche(terme) <= termes_de_recherche(texte)


class Verificateur:
    def __init__(self, catalogue: Catalogue, max_caracteres: int = MAX_CARACTERES_DEFAUT) -> None:
        self.catalogue = catalogue
        self.max_caracteres = max_caracteres
        # Noms de chaque droit (fiche + glossaire), en français et en darija.
        self._noms_droits: dict[str, list[str]] = {}
        for fiche in catalogue.fiches.values():
            noms = [fiche.nom_fr, fiche.nom_darija]
            noms += [
                t.fr
                for t in catalogue.glossaire.values()
                if jetons(t.darija) == jetons(fiche.nom_darija)
            ]
            self._noms_droits[fiche.id] = noms
        self._mots_francais = [m.darija for m in catalogue.mots_francais] + [
            m for t in catalogue.glossaire.values() for m in t.a_eviter
        ]

    def nombres_cites(self, texte: str) -> set[str]:
        """Nombres d'un texte, en chiffres ou en lettres (« زوز صغار » -> {"2"})."""
        return nombres(en_chiffres(texte, self.catalogue.nombres_en_lettres))

    def droits_cites(self, texte: str) -> set[str]:
        """Identifiants des droits dont le texte cite le nom (fr ou darija)."""
        return {
            droit_id
            for droit_id, noms in self._noms_droits.items()
            if any(_contient_terme(texte, n) for n in noms)
        }

    def verifier(
        self,
        reponse: ReponseAgent,
        resultats_outils: list[Any],
        propos_utilisatrice: Iterable[str] = (),
        resultats_du_tour: Iterable[Any] = (),
    ) -> Verdict:
        motifs: list[str] = []
        fr, darija = reponse.reponse_fr, reponse.reponse_darija
        prudence = any(
            isinstance(r, dict) and r.get("source_non_validee") is True for r in resultats_du_tour
        )

        # 6. Articles cités (avant les nombres : leurs nombres n'autorisent que leur article)
        renvoyes = _articles_renvoyes(resultats_outils)
        cites = articles_cites(fr) | articles_cites(darija)
        textes_nommes = {
            a["texte_de_loi"]
            for liste in renvoyes.values()
            for a, _ in liste
            if isinstance(a.get("texte_de_loi"), str) and _contient_terme(fr, a["texte_de_loi"])
        }
        nombres_articles: set[str] = set()
        for cle in sorted(cites):
            candidats = [
                (a, nv)
                for a, nv in renvoyes.get(cle, [])
                if not textes_nommes or a.get("texte_de_loi") in textes_nommes
            ]
            if not renvoyes.get(cle):
                motifs.append(f"article « {cle} » cité sans avoir été renvoyé par un outil")
                continue
            if not candidats:
                motifs.append(f"article « {cle} » n'appartient pas au texte de loi nommé")
                continue
            nombres_articles |= nombres(cle)
            for a, non_valide in candidats:
                nombres_articles |= nombres(f"{a.get('texte_fr') or ''} {a.get('texte_ar') or ''}")
                prudence = prudence or non_valide

        # Une page trouvée par la recherche, reprise à un tour suivant, reste non validée.
        for source in _sources_non_validees(resultats_outils):
            url, site = str(source.get("url") or ""), str(source.get("nom_site") or "")
            if (url and url in fr) or (site and _contient_terme(fr, site)):
                prudence = True

        # 1. Sources -----------------------------------------------------------------
        autorises = set().union(
            *(nombres(f) for f in _feuilles(resultats_outils)),
            *(self.nombres_cites(p) for p in propos_utilisatrice),
            nombres_articles,
        )
        nombres_fr, nombres_darija = self.nombres_cites(fr), self.nombres_cites(darija)
        for n in sorted((nombres_fr | nombres_darija) - autorises):
            motifs.append(f"nombre « {n} » absent des résultats d'outils et de ses propos")
        for n in sorted(nombres_darija - nombres_fr):
            motifs.append(f"nombre « {n} » dit en darija mais absent de reponse_fr")

        # Limite : on contrôle QUEL droit est cité, pas ce que la phrase en affirme. Un droit
        # en « manque » peut être cité (pour poser la question qui manque).
        statuts = _droits_renvoyes(resultats_outils)
        aide = self.catalogue.recherche.droit_a_proposer
        if prudence and aide not in statuts:
            statuts[aide] = None  # la réponse prudente DOIT pouvoir proposer l'aide judiciaire
        for droit_id in self.droits_cites(fr) | self.droits_cites(darija):
            if droit_id not in statuts:
                motifs.append(f"droit « {droit_id} » cité sans avoir été renvoyé par un outil")
            elif statuts[droit_id] == "non_eligible":
                motifs.append(f"droit « {droit_id} » cité alors que le moteur le juge non éligible")

        # 2. Promesses ---------------------------------------------------------------
        promesses = trouver_expressions(fr, self.catalogue.promesses.fr)
        promesses += trouver_expressions(
            darija, self.catalogue.promesses.darija, sans_prefixes=True
        )
        for p in promesses:
            motifs.append(f"promesse interdite : « {p} »")

        # 3. Forme -------------------------------------------------------------------
        for nom, texte in (("reponse_fr", fr), ("reponse_darija", darija)):
            nb = texte.count("?") + texte.count("؟")
            if nb > 1:
                motifs.append(f"{nom} : {nb} questions (une seule à la fois)")
        if len(darija) > self.max_caracteres:
            motifs.append(f"reponse_darija trop longue ({len(darija)} > {self.max_caracteres})")
        if not darija.strip():
            motifs.append("reponse_darija vide")
        # reponse_fr est ce que lisent l'agent humain et le juriste : en français.
        if len(_ARABE.findall(fr)) > len(_LATIN_LETTRES.findall(fr)):
            motifs.append("reponse_fr doit être écrite en français (pas en arabe)")

        # 4. Darija ------------------------------------------------------------------
        if contient_latin(darija):
            motifs.append("reponse_darija contient des lettres latines")
        for mot in trouver_expressions(darija, self._mots_francais, sans_prefixes=True):
            motifs.append(f"mot français transcrit : « {mot} »")
        for terme in self.catalogue.glossaire.values():
            if (
                terme.obligatoire
                and trouver_expressions(fr, [terme.fr])
                and not _contient_terme(darija, terme.darija)
            ):
                motifs.append(f"terme « {terme.fr} » : utiliser « {terme.darija} » en darija")

        # 5. Réponse prudente --------------------------------------------------------------
        if prudence:
            formules = self.catalogue.recherche.prudence
            if not trouver_expressions(fr, formules.fr):
                motifs.append(
                    "source non validée : dire en français que ce n'est pas vérifié"
                    f" (écrire « {formules.fr[0]} »)"
                )
            if not trouver_expressions(darija, formules.darija, sans_prefixes=True):
                motifs.append(
                    "source non validée : dire en darija que ce n'est pas vérifié"
                    f" (écrire « {formules.darija[0]} »)"
                )
            if statuts.get(aide) != "non_eligible" and aide not in self.droits_cites(darija):
                nom = self.catalogue.fiches[aide].nom_darija
                motifs.append(f"source non validée : proposer « {nom} »")

        return Verdict(accepte=not motifs, motifs=motifs)
