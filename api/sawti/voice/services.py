"""Services de la passerelle voix, chargés une fois au démarrage de l'API.

Chaque brique est facultative : sans modèle ASR, l'appel marche au clavier ; sans TTS,
les réponses s'affichent sans voix ; sans agent (base ou LLM injoignable), Sawti dit
qu'elle ne peut pas répondre. Rien ne fait tomber l'API.
"""

from __future__ import annotations

import asyncio
import logging
import time
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

import yaml
from pydantic import BaseModel, ConfigDict

from mcp_servers.documents.images import DepotDocuments
from mcp_servers.rules.loader import dossier_content_par_defaut
from mcp_servers.rules.models import Texte
from sawti.config import Settings
from sawti.consentement import ConfigConsentement, charger_consentement
from sawti.stats.evenements import CollecteurAppel, ConfigStats, EcrivainStats
from sawti.voice.asr import ModeleASR
from sawti.voice.tts import TTS
from sawti.voice.vad import ModeleVAD

log = logging.getLogger("sawti.voix")

# ----------------------------------------------------------------------------- textes


class TextesVoix(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    accueil: Texte
    attente: Texte
    indisponible: Texte
    touches: dict[str, str]


def charger_textes(dossier: Path | None = None) -> TextesVoix:
    chemin = (dossier or dossier_content_par_defaut()) / "voix.yaml"
    with chemin.open(encoding="utf-8") as f:
        return TextesVoix(**yaml.safe_load(f))


# ----------------------------------------------------------------------------- agent


@dataclass
class TourVocal:
    """Ce qu'un tour d'agent renvoie à la passerelle voix."""

    darija: str
    fr: str
    nature: str
    compris_fr: str = ""
    outils: list[dict[str, Any]] = field(default_factory=list)  # {nom, duree_ms, resume}
    verdicts: list[dict[str, Any]] = field(default_factory=list)  # {accepte, motifs}
    latences_ms: dict[str, float] = field(default_factory=dict)
    termine: bool = False
    alerte: str | None = None  # urgence | effacer : réponse fixe, sans LLM
    repli: bool = False  # deux refus du vérificateur : fiche validée ou phrase de repli


class Conversation(Protocol):
    async def repondre(self, texte: str) -> TourVocal: ...

    def joindre_document(self, image_id: str) -> bool:
        """True : la photo est jointe, son tour peut partir. False : mise de côté (consentement)."""
        ...

    def documents_liberes(self) -> list[str]:
        """Photos mises de côté pendant le consentement, jointes maintenant qu'elle a dit oui."""
        ...

    def fermer(self) -> None:
        """Fin d'appel : efface les photos encore mises de côté."""
        ...

    def annonce(self) -> Texte | None:
        """Ce qu'il faut dire au décroché à la place de l'accueil (consentement), ou None."""
        ...

    @property
    def consentement_attendu(self) -> bool:
        """Sa réponse au consentement est-elle encore attendue ?"""
        ...


# Ce que l'agent « entend » quand elle envoie une photo (pas un propos à elle).
TEXTE_DOCUMENT = "[Elle vient d'envoyer la photo d'un courrier.]"


class Repondeur(Protocol):
    async def ouvrir(self, telephone: str, canal: str) -> Conversation: ...


class StatsAppel:
    """Statistiques anonymes d'un appel ; sans base, ne fait rien."""

    def __init__(self, ecrivain: EcrivainStats | None, config: ConfigStats | None) -> None:
        self._ecrivain = ecrivain
        self._collecteur = CollecteurAppel(config) if ecrivain and config else None

    async def debut(self) -> None:
        if self._ecrivain and self._collecteur:
            await self._ecrivain.ecrire_sans_echec(self._collecteur.debut())

    async def tour(self, res: Any, boite: Any) -> None:
        if not (self._ecrivain and self._collecteur):
            return
        try:
            evenements = await self._collecteur.tour(res.outils, res.alerte, boite.situation)
        except Exception:
            log.exception("statistiques du tour ignorées")
            return
        await self._ecrivain.ecrire_sans_echec(evenements)
        await self._ecrivain.ecrire_questions_sans_echec(
            self._collecteur.questions_sans_fiche(res.outils)
        )


class _ConversationAgent:
    """Un appel : consentement (code, sans LLM), puis l'agent.

    Ordre à chaque tour : 1. sécurité (urgence, « efface tout »), même avant le
    consentement ; 2. consentement tant qu'il n'est pas donné ; 3. agent.
    """

    def __init__(
        self,
        agent: Any,
        etat: Any,
        boite: Any,
        stats: StatsAppel,
        consentement: ConfigConsentement | None = None,
        consentement_attendu: bool = False,
        touches: dict[str, str] | None = None,
        depot: DepotDocuments | None = None,
    ) -> None:
        self._agent, self._etat, self._boite, self._stats = agent, etat, boite, stats
        self._consentement = consentement
        self._attendu = consentement_attendu and consentement is not None
        self._touches = touches or {}
        self._depot = depot
        self._photos: list[str] = []
        self._de_cote: list[str] = []  # photos reçues avant son « oui »

    def annonce(self) -> Texte | None:
        return self._consentement.texte if self._attendu and self._consentement else None

    @property
    def consentement_attendu(self) -> bool:
        return self._attendu

    def joindre_document(self, image_id: str) -> bool:
        if self._attendu:
            # Pas encore de consentement : la photo attend sa réponse (lue après « oui »,
            # effacée après « non » ou à la fin de l'appel). Rien n'est lu avant.
            self._de_cote.append(image_id)
            return False
        self._photos.append(image_id)
        self._boite.joindre_document(image_id)
        return True

    def documents_liberes(self) -> list[str]:
        if self._attendu or not self._de_cote:
            return []
        liberes, self._de_cote = self._de_cote, []
        for image_id in liberes:
            self._photos.append(image_id)
            self._boite.joindre_document(image_id)
        return liberes

    def fermer(self) -> None:
        self._effacer_photos(self._de_cote)
        self._de_cote.clear()

    def _effacer_photos(self, ids: list[str]) -> None:
        if self._depot is None:
            return
        for image_id in ids:
            try:
                self._depot.supprimer(image_id)
            except Exception:
                log.exception("photo non effacée")

    async def repondre(self, texte: str) -> TourVocal:
        if self._attendu:
            alerte = self._agent.orchestrateur.controle.controler(
                texte, self._etat.empreinte_urgence
            )
            if alerte is None:
                return await self._consentir(texte)
            # urgence ou « efface tout » : l'orchestrateur les traite, sans LLM.
        res = await self._agent.orchestrateur.tour(self._etat, self._boite, texte)
        if res.alerte == "effacer":
            self._effacer_photos(self._photos)
            self._photos.clear()
        await self._stats.tour(res, self._boite)
        r = res.reponse
        return TourVocal(
            darija=r.reponse_darija,
            fr=r.reponse_fr,
            nature=r.type,
            compris_fr=r.compris_fr,
            outils=[
                {
                    "nom": o.nom,
                    "duree_ms": round(o.duree_ms),
                    "resume": f"{o.arguments} -> {'erreur : ' + o.erreur if o.erreur else 'ok'}",
                }
                for o in res.outils
            ],
            verdicts=[v.model_dump() for v in res.verdicts],
            latences_ms=dict(res.latences_ms),
            termine=bool(self._etat.termine),
            alerte=res.alerte,
            repli=bool(res.repli),
        )

    async def _consentir(self, texte: str) -> TourVocal:
        c = self._consentement
        assert c is not None
        debut = time.perf_counter()
        decision = c.decider(texte, self._touches)
        sid = self._etat.session_id
        if decision == "oui":
            await asyncio.to_thread(
                self._agent.service_dossier.enregistrer_consentement, sid, c.version
            )
            self._attendu = False
            t, nature, resume = c.merci, "question", f"version {c.version} acceptée, horodatée"
        elif decision == "non":
            await self._boite.effacer()  # rien n'est gardé
            self._effacer_photos(self._photos + self._de_cote)
            self._de_cote.clear()
            self._etat.termine = True
            t, nature, resume = c.refus, "fin", "refusé : dossier effacé"
        else:
            t, nature, resume = c.redemander, "question", "réponse pas claire : on redemande"
        ms = (time.perf_counter() - debut) * 1000
        return TourVocal(
            darija=t.darija,
            fr=t.fr,
            nature=nature,
            compris_fr="(consentement)",
            outils=[{"nom": "consentement", "duree_ms": round(ms), "resume": resume}],
            latences_ms={"consentement": ms},
            termine=decision == "non",
        )


class RepondeurAgent:
    """Branche l'agent de la phase 3 (sawti.agent) sur l'appel vocal."""

    def __init__(
        self,
        agent: Any,
        stats: EcrivainStats | None = None,
        config_stats: ConfigStats | None = None,
        consentement: ConfigConsentement | None = None,
        touches: dict[str, str] | None = None,
        depot: DepotDocuments | None = None,
    ) -> None:
        self._agent = agent
        self._stats, self._config_stats = stats, config_stats
        self._consentement, self._touches, self._depot = consentement, touches, depot

    async def ouvrir(self, telephone: str, canal: str) -> Conversation:
        etat, boite = await self._agent.nouvelle_session(telephone, None, canal=canal)
        attendu = False
        if self._consentement is not None:
            attendu = not await asyncio.to_thread(
                self._agent.service_dossier.consentement_a_jour,
                etat.session_id,
                self._consentement.version,
            )
        stats = StatsAppel(self._stats, self._config_stats)
        await stats.debut()
        return _ConversationAgent(
            self._agent,
            etat,
            boite,
            stats,
            consentement=self._consentement,
            consentement_attendu=attendu,
            touches=self._touches,
            depot=self._depot,
        )


# ----------------------------------------------------------------------------- services


@dataclass
class ServicesVoix:
    textes: TextesVoix
    repondeur: Repondeur | None = None
    vad: ModeleVAD | None = None
    asr: ModeleASR | None = None
    tts: TTS | None = None
    attente_ms: int = 1500
    silence_fin_ms: int = 900
    _cache: dict[str, list[bytes]] = field(default_factory=dict)
    _verrou: asyncio.Lock = field(default_factory=asyncio.Lock)

    async def audio_fixe(self, cle: str) -> list[bytes]:
        """Audio d'une phrase fixe (accueil, attente…), synthétisé une seule fois."""
        if self.tts is None:
            return []
        async with self._verrou:
            if cle not in self._cache:
                texte: Texte = getattr(self.textes, cle)
                self._cache[cle] = [a async for a in self.tts.parler(texte.darija)]
            return self._cache[cle]


async def demarrer_voix(settings: Settings, pile: AsyncExitStack) -> ServicesVoix:
    """Charge ce qui est disponible ; journalise ce qui manque."""
    sv = ServicesVoix(
        textes=charger_textes(),
        attente_ms=settings.sawti_wait_clip_after_ms,
        silence_fin_ms=settings.sawti_vad_silence_ms,
    )

    vad_chemin = Path(settings.sawti_vad_model)
    asr_dossier = Path(settings.linto_model_dir)
    whisper_dossier = Path(settings.whisper_model_dir)
    if vad_chemin.exists() and settings.sawti_asr_backend == "whisper":
        from sawti.voice.asr import WhisperTunisien
        from sawti.voice.vad import SileroVAD

        try:
            sv.vad = SileroVAD(vad_chemin)
            sv.asr = await asyncio.to_thread(WhisperTunisien, whisper_dossier)
            log.info("ASR Whisper tunisien (%s) et VAD Silero chargés", sv.asr.appareil)
        except Exception:
            log.exception("Whisper indisponible (modèle ou torch/transformers) : retour à LinTO")
            sv.vad = sv.asr = None
    if sv.asr is None and vad_chemin.exists() and asr_dossier.is_dir():
        from sawti.voice.asr import LintoVosk
        from sawti.voice.vad import SileroVAD

        try:
            sv.vad = SileroVAD(vad_chemin)
            sv.asr = await asyncio.to_thread(LintoVosk, asr_dossier)
            log.info("ASR LinTO et VAD Silero chargés")
        except Exception:
            log.exception("échec du chargement ASR/VAD : appel au clavier seulement")
            sv.vad = sv.asr = None
    elif sv.asr is None:
        log.warning("modèles vocaux absents (py -3.12 scripts/download_models.py)")

    try:
        from sawti.voice.tts import creer_tts

        sv.tts = creer_tts(settings)
    except Exception:
        log.exception("TTS indisponible : réponses sans voix")

    try:
        from sawti.agent.session import ouvrir_agent

        agent = await pile.enter_async_context(ouvrir_agent(settings))
        sv.repondeur = RepondeurAgent(
            agent,
            *_stats(settings),
            consentement=charger_consentement(),
            touches=sv.textes.touches,
            depot=DepotDocuments(
                Path(settings.sawti_documents_dir), settings.sawti_documents_retention_h
            ),
        )
        log.info("agent prêt (%s)", agent.llm.nom)
    except Exception:
        log.exception("agent indisponible (base, SAWTI_HMAC_SECRET ou LLM)")

    return sv


def _stats(settings: Settings) -> tuple[EcrivainStats | None, ConfigStats | None]:
    """Statistiques anonymes de l'écran ministère (schéma stats), si la base est configurée."""
    if not settings.database_url:
        return None, None
    from sawti.dossier.db import fabrique_sessions
    from sawti.stats.evenements import charger_config_stats

    return EcrivainStats(fabrique_sessions(settings.database_url)), charger_config_stats()
