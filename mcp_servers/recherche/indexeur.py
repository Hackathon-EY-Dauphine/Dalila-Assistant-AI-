"""Construction de l'index local : pages des seuls domaines de la liste blanche.

Parcours en largeur depuis ``pages_depart`` (ou l'accueil), liens du MÊME site seulement,
robots.txt respecté, une pause entre deux pages. Aucune page hors liste blanche n'est
jamais téléchargée, même après une redirection.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
import urllib.robotparser
from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass, field
from html.parser import HTMLParser
from urllib.parse import urldefrag, urljoin, urlparse

import httpx

from mcp_servers.recherche.index import Index, Passage, decouper
from mcp_servers.rules.models import SiteOfficiel

log = logging.getLogger("sawti.indexeur")
AGENT = "SawtiIndex/0.1 (recherche de sources officielles, projet etudiant)"  # ASCII (en-tete HTTP)
_IGNORES = {"script", "style", "noscript", "nav", "footer", "header", "svg", "form"}
_EXTENSIONS_EXCLUES = (".pdf", ".jpg", ".jpeg", ".png", ".gif", ".zip", ".doc", ".docx", ".xls")


class _Extracteur(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.titre = ""
        self.morceaux: list[str] = []
        self.liens: list[str] = []
        self._profondeur_ignoree = 0
        self._dans_titre = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _IGNORES:
            self._profondeur_ignoree += 1
        elif tag == "title":
            self._dans_titre = True
        elif tag == "a":
            href = dict(attrs).get("href")
            if href:
                self.liens.append(href)
        if tag in {"p", "br", "li", "h1", "h2", "h3", "h4", "div", "tr"}:
            self.morceaux.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in _IGNORES and self._profondeur_ignoree:
            self._profondeur_ignoree -= 1
        elif tag == "title":
            self._dans_titre = False

    def handle_data(self, data: str) -> None:
        if self._dans_titre:
            self.titre += data
        elif not self._profondeur_ignoree:
            self.morceaux.append(data)

    def texte(self) -> str:
        lignes = (" ".join(m.split()) for m in "".join(self.morceaux).split("\n"))
        return "\n".join(ligne for ligne in lignes if len(ligne) > 2)


def extraire(html: str) -> tuple[str, str, list[str]]:
    e = _Extracteur()
    e.feed(html)
    return " ".join(e.titre.split()), e.texte(), e.liens


@dataclass
class Rapport:
    pages: dict[str, int] = field(default_factory=dict)  # domaine -> pages indexées
    erreurs: dict[str, str] = field(default_factory=dict)  # domaine -> première erreur


def _site_de(url: str, sites: Sequence[SiteOfficiel]) -> SiteOfficiel | None:
    p = urlparse(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        return None
    return next((s for s in sites if s.couvre(p.hostname)), None)


async def _robots(client: httpx.AsyncClient, base: str) -> urllib.robotparser.RobotFileParser:
    rp = urllib.robotparser.RobotFileParser()
    try:
        r = await client.get(urljoin(base, "/robots.txt"))
        rp.parse(r.text.splitlines() if r.status_code == 200 else [])
    except httpx.HTTPError:
        rp.parse([])
    return rp


async def indexer_site(
    client: httpx.AsyncClient,
    site: SiteOfficiel,
    sites: Sequence[SiteOfficiel],
    max_pages: int,
    pause_s: float,
    rapport: Rapport,
) -> list[Passage]:
    departs = list(site.pages_depart) or [f"https://www.{site.domaine}/"]
    file = deque((u, 0) for u in departs)
    vues: set[str] = set()
    passages: list[Passage] = []
    robots = await _robots(client, departs[0])
    nb = 0
    while file and nb < max_pages:
        url, profondeur = file.popleft()
        url = urldefrag(url)[0]
        if url in vues or _site_de(url, sites) is not site or not robots.can_fetch(AGENT, url):
            continue
        vues.add(url)
        try:
            r = await client.get(url)
        except httpx.HTTPError as e:
            rapport.erreurs.setdefault(site.domaine, f"{e.__class__.__name__} {e}"[:200])
            continue
        finally:
            await asyncio.sleep(pause_s)
        # Une redirection hors liste blanche est ignorée.
        if _site_de(str(r.url), sites) is not site:
            continue
        if r.status_code != 200 or "html" not in r.headers.get("content-type", ""):
            continue
        titre, texte, liens = extraire(r.text)
        nb += 1
        passages += [
            Passage(url=str(r.url), domaine=site.domaine, nom_site=site.nom, titre=titre, texte=t)
            for t in decouper(texte)
            if len(t) >= 80
        ]
        if profondeur < 2:
            for href in liens:
                suivant = urljoin(str(r.url), href)
                if not urlparse(suivant).path.lower().endswith(_EXTENSIONS_EXCLUES):
                    file.append((suivant, profondeur + 1))
    rapport.pages[site.domaine] = nb
    return passages


async def construire_index(
    sites: Sequence[SiteOfficiel],
    *,
    max_pages_par_site: int = 40,
    pause_s: float = 1.0,
    client: httpx.AsyncClient | None = None,
) -> tuple[Index, Rapport]:
    rapport = Rapport()
    propre = client is None
    client = client or httpx.AsyncClient(
        timeout=20, follow_redirects=True, headers={"User-Agent": AGENT}
    )
    try:
        resultats = await asyncio.gather(
            *(indexer_site(client, s, sites, max_pages_par_site, pause_s, rapport) for s in sites)
        )
    finally:
        if propre:
            await client.aclose()
    passages = [p for r in resultats for p in r]
    return Index(cree_le=dt.datetime.now(dt.UTC), passages=passages), rapport
