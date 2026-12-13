"""WebSocket d'appel ``/ws/call`` (contrat docs/AVANCEMENT.md §5.4).

Navigateur -> serveur : trames binaires PCM 16 bits 16 kHz mono, et JSON
  {"type": "texte", "texte": "..."} | {"type": "touche", "valeur": "1"} | {"type": "raccrocher"}
  {"type": "document", "image_id": "..."}   photo déjà envoyée par POST /api/documents

Serveur -> navigateur : trames binaires (une phrase MP3 chacune), et JSON
  config, transcription, reponse, outil, verificateur, latences, etat, plus :
  {"type": "couper"}   elle parle par-dessus Sawti : arrêter la lecture tout de suite
  {"type": "erreur", "message": "..."}
  {"type": "appareil", "id": "..."}   application mobile, premier appel : identifiant à garder
  {"type": "document", "statut": "lecture" | "en_attente"}   photo lue, ou gardée jusqu'au « oui »
  {"type": "consentement", "attendu": true | false}   sa réponse au consentement est attendue

Un tour : VAD (fin de parole) -> ASR final -> agent (sécurité, LLM, outils, vérificateur)
-> TTS phrase par phrase. Si l'agent tarde plus de SAWTI_WAIT_CLIP_AFTER_MS, le clip
d'attente part tout de suite. Chaque étape est chronométrée.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from mcp_servers.common import Refus
from mcp_servers.documents.images import image_id_valide
from mcp_servers.rules.models import Texte
from sawti.appli import cle_appareil, nouvel_appareil, tickets
from sawti.metrics import Chrono
from sawti.voice import TAUX
from sawti.voice.asr import Reconnaisseur, Transcription
from sawti.voice.services import TEXTE_DOCUMENT, Conversation, ServicesVoix, TourVocal
from sawti.voice.vad import Detecteur

log = logging.getLogger("sawti.voix")
routeur = APIRouter()

TELEPHONE_DEMO = "+216 20 000 001"  # numéro FICTIF
AVANCE_OCTETS = TAUX * 2 * 300 // 1000  # 300 ms de PCM 16 bits gardées avant sa parole


class SessionAppel:
    def __init__(self, ws: WebSocket, sv: ServicesVoix) -> None:
        self.ws, self.sv = ws, sv
        self.detecteur: Detecteur | None = None
        self.rec: Reconnaisseur | None = None
        if sv.vad is not None and sv.asr is not None:
            self.detecteur = Detecteur(sv.vad, silence_fin_ms=sv.silence_fin_ms)
            self.rec = sv.asr.reconnaisseur()
        self._avance = bytearray()  # audio juste avant le début de sa parole
        self.conv: Conversation | None = None
        self.parole: asyncio.Task[None] | None = None
        self.taches: set[asyncio.Task[None]] = set()
        self._envoi = asyncio.Lock()
        self._un_tour_a_la_fois = asyncio.Lock()
        self.fini = asyncio.Event()

    # ---------------------------------------------------------------------- envoi

    async def json(self, **message: Any) -> None:
        async with self._envoi:
            await self.ws.send_text(json.dumps(message, ensure_ascii=False))

    async def audio(self, trame: bytes) -> None:
        async with self._envoi:
            await self.ws.send_bytes(trame)

    def _lancer(self, coro: Any) -> asyncio.Task[None]:
        t: asyncio.Task[None] = asyncio.create_task(coro)
        self.taches.add(t)
        t.add_done_callback(self.taches.discard)
        return t

    # ---------------------------------------------------------------------- boucle

    async def executer(self, telephone: str, appareil: str | None = None) -> None:
        await self.ws.accept()
        try:
            await self.json(
                type="config",
                micro=self.detecteur is not None,
                agent=self.sv.repondeur is not None,
                voix=self.sv.tts.format_audio if self.sv.tts else None,
            )
            if appareil is not None:  # à garder par l'application, sur ce téléphone seulement
                await self.json(type="appareil", id=appareil)
            if self.sv.repondeur is not None:
                try:
                    self.conv = await self.sv.repondeur.ouvrir(telephone, "web")
                except Exception:
                    log.exception("ouverture de session impossible")
            await self.json(type="etat", valeur="parle")
            # Consentement à demander : remplace l'accueil. Dans les deux cas le texte est
            # aussi envoyé (bulle à l'écran), puis on passe en écoute.
            annonce = self.conv.annonce() if self.conv is not None else None
            texte, compris = (
                (annonce, "(consentement)") if annonce else (self.sv.textes.accueil, "(accueil)")
            )
            await self.json(
                type="reponse",
                darija=texte.darija,
                fr=texte.fr,
                nature="question",
                compris_fr=compris,
                alerte=None,
                repli=False,
            )
            await self._signaler_consentement()
            self.parole = self._lancer(self._accueillir(annonce))
            recepteur = asyncio.create_task(self._recevoir())
            fin = asyncio.create_task(self.fini.wait())
            await asyncio.wait({recepteur, fin}, return_when=asyncio.FIRST_COMPLETED)
            recepteur.cancel()
            fin.cancel()
        except WebSocketDisconnect:
            pass
        finally:
            if self.conv is not None:
                with contextlib.suppress(Exception):
                    self.conv.fermer()
            for t in list(self.taches):
                t.cancel()
            with contextlib.suppress(Exception):
                await self.json(type="etat", valeur="fin")
                await self.ws.close()

    async def _recevoir(self) -> None:
        while True:
            msg = await self.ws.receive()
            if msg["type"] == "websocket.disconnect":
                return
            if (pcm := msg.get("bytes")) is not None:
                await self._pcm(pcm)
            elif (texte := msg.get("text")) is not None and await self._commande(json.loads(texte)):
                return

    async def _commande(self, m: dict[str, Any]) -> bool:
        """Renvoie True pour raccrocher."""
        if m.get("type") == "raccrocher":
            return True
        if m.get("type") == "texte" and str(m.get("texte", "")).strip():
            self._lancer(self._tour(str(m["texte"]).strip(), Chrono()))
        elif m.get("type") == "touche" and (t := self.sv.textes.touches.get(str(m.get("valeur")))):
            self._lancer(self._tour(t, Chrono()))
        elif m.get("type") == "document" and self.conv is not None:
            try:
                jointe = self.conv.joindre_document(image_id_valide(str(m.get("image_id"))))
            except Refus as e:
                await self.json(type="erreur", message=str(e))
                return False
            # Mise de côté (consentement en cours) : lue juste après son « oui ».
            await self.json(type="document", statut="lecture" if jointe else "en_attente")
            if jointe:
                self._lancer(self._tour(TEXTE_DOCUMENT, Chrono()))
        return False

    # ---------------------------------------------------------------------- micro

    async def _pcm(self, pcm: bytes) -> None:
        """L'ASR ne reçoit que sa parole (selon le VAD), précédée de ~300 ms pour garder la
        première syllabe. Le silence et l'écho de Dalila entre deux phrases restent dehors :
        Whisper, qui transcrit la phrase d'un bloc, inventerait du texte sur ce silence."""
        if self.detecteur is None or self.rec is None:
            return
        partiel: Transcription | None = None
        if self.detecteur.en_parole:
            partiel = await asyncio.to_thread(self.rec.accepter, pcm)
        else:
            self._avance += pcm
            del self._avance[: max(0, len(self._avance) - AVANCE_OCTETS)]
        for evenement in self.detecteur.ajouter(pcm):
            if evenement == "debut":
                await self._couper()
                avance, self._avance = bytes(self._avance), bytearray()
                partiel = await asyncio.to_thread(self.rec.accepter, avance)
            else:
                chrono = Chrono()
                with chrono.etape("asr"):
                    final = await asyncio.to_thread(self.rec.finir)
                if final.texte:
                    await self.json(type="transcription", texte=final.texte, final=True)
                    self._lancer(self._tour(final.texte, chrono))
                partiel = None
        if partiel is not None and partiel.texte:
            await self.json(type="transcription", texte=partiel.texte, final=False)

    async def _couper(self) -> None:
        """Elle parle : Sawti se tait tout de suite (côté serveur et navigateur)."""
        if self.parole is not None and not self.parole.done():
            self.parole.cancel()
        await self.json(type="couper")

    # ---------------------------------------------------------------------- tour

    async def _tour(self, texte: str, chrono: Chrono) -> None:
        async with self._un_tour_a_la_fois:
            await self.json(type="etat", valeur="reflechit")
            res = await self._repondre(texte, chrono)
            for o in res.outils:
                await self.json(type="outil", **o)
            for v in res.verdicts:
                await self.json(type="verificateur", **v)
            await self.json(
                type="reponse",
                darija=res.darija,
                fr=res.fr,
                nature=res.nature,
                compris_fr=res.compris_fr,
                alerte=res.alerte,
                repli=res.repli,
            )
            for etape, ms in res.latences_ms.items():
                if etape != "total":
                    chrono.noter(etape if etape != "llm" else "agent_llm", ms)

            # Si elle a recommencé à parler pendant la réflexion, on ne parle pas par-dessus.
            if not (self.detecteur and self.detecteur.en_parole):
                await self.json(type="etat", valeur="parle")
                self.parole = self._lancer(self._dire(res.darija, chrono))
                await asyncio.wait({self.parole})
            await self.json(type="latences", etapes=chrono.etapes, total=chrono.total_ms())
            await self._signaler_consentement()
            if res.termine:
                self.fini.set()
            elif self.conv is not None and self.conv.documents_liberes():
                # Elle vient de dire oui : la photo mise de côté est lue tout de suite.
                await self.json(type="document", statut="lecture")
                self._lancer(self._tour(TEXTE_DOCUMENT, Chrono()))
            else:
                await self.json(type="etat", valeur="ecoute")

    async def _signaler_consentement(self) -> None:
        """L'application montre alors deux gros boutons oui / non (sans ambiguïté)."""
        if self.conv is not None:
            await self.json(type="consentement", attendu=self.conv.consentement_attendu)

    async def _repondre(self, texte: str, chrono: Chrono) -> TourVocal:
        if self.conv is None:
            t = self.sv.textes.indisponible
            return TourVocal(darija=t.darija, fr=t.fr, nature="information")
        with chrono.etape("agent"):
            tache = asyncio.ensure_future(self.conv.repondre(texte))
            fait, _ = await asyncio.wait({tache}, timeout=self.sv.attente_ms / 1000)
            if not fait:
                self.parole = self._lancer(self._dire_fixe("attente"))
            try:
                return await tache
            except Exception as e:
                log.exception("tour d'agent en échec")
                await self.json(type="erreur", message=f"agent : {e.__class__.__name__}")
                t = self.sv.textes.indisponible
                return TourVocal(darija=t.darija, fr=t.fr, nature="information")

    # ---------------------------------------------------------------------- voix

    async def _dire(self, texte: str, chrono: Chrono | None = None) -> None:
        if self.sv.tts is None:
            return
        try:
            with chrono.etape("tts") if chrono else contextlib.nullcontext():
                flux = self.sv.tts.parler(texte)
                premiere = await anext(flux, None)
            if premiere is None:
                return
            await self.audio(premiere)
            async for trame in flux:
                await self.audio(trame)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            log.exception("TTS en échec")
            await self.json(type="erreur", message=f"voix : {e.__class__.__name__}")

    async def _accueillir(self, annonce: Texte | None) -> None:
        try:
            if annonce is not None:
                await self._dire(annonce.darija)
            else:
                await self._dire_fixe("accueil")
        finally:
            with contextlib.suppress(Exception):
                await self.json(type="etat", valeur="ecoute")

    async def _dire_fixe(self, cle: str) -> None:
        try:
            for trame in await self.sv.audio_fixe(cle):
                await self.audio(trame)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            log.exception("TTS en échec")
            await self.json(type="erreur", message=f"voix : {e.__class__.__name__}")


@routeur.websocket("/ws/call")
async def appel(ws: WebSocket) -> None:
    sv: ServicesVoix | None = getattr(ws.app.state, "voix", None)
    if sv is None:
        await ws.close(code=1011, reason="passerelle voix non démarrée")
        return
    session = SessionAppel(ws, sv)
    # Application mobile : ticket à usage unique (code déjà vérifié par POST /api/appli/ticket),
    # ou premier appel sans rien (identifiant d'appareil neuf, renvoyé à l'application).
    if (ticket := ws.query_params.get("ticket")) is not None:
        cle = tickets.prendre(ticket)
        if cle is None:
            await ws.close(code=4401, reason="ticket invalide ou expiré")
            return
        await session.executer(cle)
    elif ws.query_params.get("appli") == "1":
        appareil = nouvel_appareil()
        await session.executer(cle_appareil(appareil), appareil=appareil)
    else:  # page de démo de l'équipe (numéro FICTIF), voir docs/SECURITE.md §1
        await session.executer(ws.query_params.get("telephone", TELEPHONE_DEMO))
