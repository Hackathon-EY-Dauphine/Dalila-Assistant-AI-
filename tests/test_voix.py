"""Passerelle voix testée sans modèle ni réseau : faux VAD, ASR, TTS et agent.

Le vrai Silero VAD n'est testé que s'il a été téléchargé (scripts/download_models.py).
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.testclient import WebSocketTestSession

from mcp_servers.rules import Catalogue
from mcp_servers.rules.models import Texte
from mcp_servers.rules.texte import contient_latin, trouver_expressions
from sawti.metrics import Chrono
from sawti.voice.appel import AVANCE_OCTETS, routeur
from sawti.voice.asr import Transcription
from sawti.voice.services import TEXTE_DOCUMENT, ServicesVoix, TourVocal, charger_textes
from sawti.voice.tts import phrases
from sawti.voice.vad import FENETRE, Detecteur, Signal

RACINE = Path(__file__).resolve().parents[1]
FORT = (np.full(1600, 8000, dtype="<i2")).tobytes()  # 100 ms de « parole »
SILENCE = bytes(3200)  # 100 ms de silence

# ----------------------------------------------------------------------------- faux


class FauxVAD:
    """Parole = signal fort."""

    def nouvel_etat(self) -> object:
        return None

    def probabilite(self, fenetre: Signal, etat: object) -> tuple[float, object]:
        return (0.9 if float(np.abs(fenetre).max()) > 0.1 else 0.0), etat


class FauxReconnaisseur:
    def __init__(self) -> None:
        self.octets = 0
        self.total = 0  # tout l'audio reçu, jamais remis à zéro

    def accepter(self, pcm: bytes) -> Transcription | None:
        self.octets += len(pcm)
        self.total += len(pcm)
        return Transcription("راجلي", final=False) if self.octets == len(FORT) else None

    def finir(self) -> Transcription:
        self.octets = 0
        return Transcription("راجلي ما عادش يخلّص", final=True)


class FauxASR:
    def __init__(self) -> None:
        self.recs: list[FauxReconnaisseur] = []

    def reconnaisseur(self) -> FauxReconnaisseur:
        self.recs.append(FauxReconnaisseur())
        return self.recs[-1]


class FauxTTS:
    format_audio = "audio/mpeg"

    async def parler(self, texte: str) -> AsyncIterator[bytes]:
        for p in phrases(texte):
            yield ("MP3:" + p).encode()


class FausseConversation:
    def __init__(self, delai: float = 0.0, termine: bool = False) -> None:
        self.delai, self.termine, self.recus = delai, termine, []
        self.documents: list[str] = []
        self.texte_annonce: Texte | None = None

    def joindre_document(self, image_id: str) -> bool:
        self.documents.append(image_id)
        return True

    def documents_liberes(self) -> list[str]:
        return []

    consentement_attendu = False

    def fermer(self) -> None:
        pass

    def annonce(self) -> Texte | None:
        return self.texte_annonce

    async def repondre(self, texte: str) -> TourVocal:
        self.recus.append(texte)
        await asyncio.sleep(self.delai)
        return TourVocal(
            darija="فهمتك. من قدّاش ما عادش يخلّص؟",
            fr="Je t'ai comprise. Depuis quand il ne paie plus ?",
            nature="question",
            outils=[{"nom": "enregistrer_situation", "duree_ms": 3, "resume": "ok"}],
            verdicts=[{"accepte": True, "motifs": []}],
            latences_ms={"securite": 0.1, "llm": 10.0, "total": 12.0},
            termine=self.termine,
        )


class FauxRepondeur:
    def __init__(self, conv: FausseConversation) -> None:
        self.conv = conv

    async def ouvrir(self, telephone: str, canal: str) -> FausseConversation:
        return self.conv


def services(conv: FausseConversation | None = None, **kw: Any) -> ServicesVoix:
    return ServicesVoix(
        textes=charger_textes(),
        repondeur=FauxRepondeur(conv) if conv else None,
        **({"vad": FauxVAD(), "asr": FauxASR(), "tts": FauxTTS()} | kw),
    )


@pytest.fixture
def conv() -> FausseConversation:
    return FausseConversation()


def appel(sv: ServicesVoix) -> Iterator[WebSocketTestSession]:
    app = FastAPI()
    app.include_router(routeur)
    app.state.voix = sv
    with TestClient(app) as client, client.websocket_connect("/ws/call") as ws:
        yield ws


def lire(ws: WebSocketTestSession) -> dict[str, Any]:
    m = ws.receive()
    if m.get("bytes") is not None:
        return {"type": "audio", "data": m["bytes"].decode()}
    if m["type"] == "websocket.close":
        return {"type": "ferme"}
    return dict(json.loads(m["text"]))


def jusqua(ws: WebSocketTestSession, type_: str, valeur: str | None = None) -> list[dict[str, Any]]:
    """Lit les messages jusqu'au premier du type voulu (inclus)."""
    vus = []
    for _ in range(50):
        m = lire(ws)
        vus.append(m)
        if m["type"] == type_ and (valeur is None or m.get("valeur") == valeur):
            return vus
    raise AssertionError(f"{type_} jamais reçu : {vus}")


def decrocher(ws: WebSocketTestSession) -> list[dict[str, Any]]:
    """Config, état « parle », le texte de l'accueil, l'accueil en entier (une trame par
    phrase), puis l'état « ecoute »."""
    n = len(phrases(charger_textes().accueil.darija))
    vus: list[dict[str, Any]] = []
    while sum(m["type"] == "audio" for m in vus) < n:
        vus += jusqua(ws, "audio")
    vus += jusqua(ws, "etat", "ecoute")
    return vus


# ----------------------------------------------------------------------------- unités


def test_phrases() -> None:
    assert phrases("عسلامة، أنا دليلة. نسمع فيك، احكيلي.") == [
        "عسلامة، أنا دليلة.",
        "نسمع فيك، احكيلي.",
    ]
    assert phrases("باهي. تنجم تعاود؟ شكرا برشا.") == ["باهي. تنجم تعاود؟", "شكرا برشا."]
    assert phrases("  ") == []


def test_chrono() -> None:
    c = Chrono()
    with c.etape("asr"):
        pass
    c.noter("asr", 10.4)
    c.noter("tts", 5)
    assert c.etapes["asr"] >= 10
    assert c.etapes["tts"] == 5


def test_detecteur_debut_et_fin() -> None:
    d = Detecteur(FauxVAD(), silence_fin_ms=600)
    assert d.ajouter(SILENCE * 3) == []
    assert d.ajouter(FORT * 2) == ["debut"]
    assert d.en_parole
    assert d.ajouter(SILENCE * 4) == []  # 400 ms : pas encore la fin
    assert d.ajouter(SILENCE * 3) == ["fin"]
    assert not d.en_parole


def test_detecteur_ignore_un_clic() -> None:
    d = Detecteur(FauxVAD())
    clic = np.zeros(FENETRE * 4, dtype="<i2")
    clic[:FENETRE] = 8000  # une seule fenêtre de 32 ms
    assert d.ajouter(clic.tobytes()) == []


def test_textes_voix_en_darija_propre(catalogue: Catalogue) -> None:
    t = charger_textes()
    interdits = [m.darija for m in catalogue.mots_francais]
    for nom in ("accueil", "attente", "indisponible"):
        darija = getattr(t, nom).darija
        assert not contient_latin(darija), nom
        assert not trouver_expressions(darija, interdits), nom
    assert set(t.touches) == {"0", "1", "2", "3"}


@pytest.mark.skipif(
    not (RACINE / "models" / "silero_vad.onnx").exists(), reason="Silero VAD non téléchargé"
)
def test_silero_reel_sur_du_silence() -> None:
    pytest.importorskip("onnxruntime")  # installé dans l'image Docker, pas forcément en local
    from sawti.voice.vad import SileroVAD

    d = Detecteur(SileroVAD(RACINE / "models" / "silero_vad.onnx"))
    assert d.ajouter(SILENCE * 20) == []


# ----------------------------------------------------------------------------- appel


@pytest.fixture
def ws(conv: FausseConversation) -> Iterator[WebSocketTestSession]:
    yield from appel(services(conv))


def test_decroche_et_dit_laccueil(ws: WebSocketTestSession) -> None:
    vus = decrocher(ws)
    assert vus[0] == {"type": "config", "micro": True, "agent": True, "voix": "audio/mpeg"}
    assert {"type": "etat", "valeur": "parle"} in vus
    assert next(m for m in vus if m["type"] == "audio")["data"].startswith("MP3:عسلامة")


def test_tour_au_clavier(ws: WebSocketTestSession, conv: FausseConversation) -> None:
    decrocher(ws)
    ws.send_json({"type": "texte", "texte": "راجلي ما عادش يخلّص"})
    vus = jusqua(ws, "etat", "ecoute")
    types = [m["type"] for m in vus]
    assert types == [
        "etat", "outil", "verificateur", "reponse", "etat", "audio", "latences",
        "consentement", "etat",
    ]  # fmt: skip
    assert vus[-2] == {"type": "consentement", "attendu": False}
    assert conv.recus == ["راجلي ما عادش يخلّص"]
    reponse = vus[3]
    assert reponse["darija"] == "فهمتك. من قدّاش ما عادش يخلّص؟"
    assert reponse["nature"] == "question"
    latences = vus[6]["etapes"]
    assert {"agent", "agent_llm", "securite", "tts"} <= set(latences)


def test_tour_a_la_voix(ws: WebSocketTestSession, conv: FausseConversation) -> None:
    decrocher(ws)
    for trame in [FORT] * 3 + [SILENCE] * 10:
        ws.send_bytes(trame)
    vus = jusqua(ws, "etat", "ecoute")
    assert {"type": "couper"} in vus  # elle a commencé à parler
    assert {"type": "transcription", "texte": "راجلي", "final": False} in vus
    assert {"type": "transcription", "texte": "راجلي ما عادش يخلّص", "final": True} in vus
    assert conv.recus == ["راجلي ما عادش يخلّص"]
    assert "asr" in next(m for m in vus if m["type"] == "latences")["etapes"]


def test_touche(ws: WebSocketTestSession, conv: FausseConversation) -> None:
    decrocher(ws)
    ws.send_json({"type": "touche", "valeur": "0"})
    jusqua(ws, "etat", "ecoute")
    assert conv.recus == [charger_textes().touches["0"]]


def test_photo_envoyee(ws: WebSocketTestSession, conv: FausseConversation) -> None:
    decrocher(ws)
    ws.send_json({"type": "document", "image_id": "../../.env"})
    assert ws.receive_json() == {"type": "erreur", "message": "identifiant de document invalide"}
    image_id = "0123456789abcdef0123456789abcdef"
    ws.send_json({"type": "document", "image_id": image_id})
    jusqua(ws, "etat", "ecoute")
    assert conv.documents == [image_id] and conv.recus == [TEXTE_DOCUMENT]


def test_clip_dattente_si_lagent_tarde() -> None:
    for ws in appel(services(FausseConversation(delai=0.3), attente_ms=20)):
        decrocher(ws)
        ws.send_json({"type": "texte", "texte": "سلام"})
        vus = jusqua(ws, "reponse")
        audios = [m["data"] for m in vus if m["type"] == "audio"]
        assert audios and audios[0].startswith("MP3:نشوف")


def test_sans_agent_sawti_dit_quelle_ne_peut_pas_repondre() -> None:
    for ws in appel(services(None)):
        assert decrocher(ws)[0]["agent"] is False
        ws.send_json({"type": "texte", "texte": "سلام"})
        reponse = jusqua(ws, "reponse")[-1]
        assert reponse["darija"] == charger_textes().indisponible.darija


def test_fin_de_conversation_raccroche() -> None:
    for ws in appel(services(FausseConversation(termine=True))):
        decrocher(ws)
        ws.send_json({"type": "texte", "texte": "امسح كل شي"})
        assert jusqua(ws, "etat", "fin")


def test_raccrocher(ws: WebSocketTestSession) -> None:
    decrocher(ws)
    ws.send_json({"type": "raccrocher"})
    assert jusqua(ws, "etat", "fin")


# ======================================================== ASR : filtrage et Whisper


def test_asr_ne_recoit_que_sa_parole(conv: FausseConversation) -> None:
    """2 s de bruit avant qu'elle parle : l'ASR n'en reçoit que les 300 ms d'avance."""
    asr = FauxASR()
    for ws in appel(services(conv, asr=asr)):
        decrocher(ws)
        for trame in [SILENCE] * 20 + [FORT] * 3 + [SILENCE] * 10:
            ws.send_bytes(trame)
        jusqua(ws, "etat", "ecoute")
    recu = asr.recs[-1].total
    assert (
        AVANCE_OCTETS + 2 * len(FORT) <= recu <= AVANCE_OCTETS + 2 * len(FORT) + 10 * len(SILENCE)
    )
    assert conv.recus == ["راجلي ما عادش يخلّص"]


class FauxWhisper:
    """Remplace le vrai modèle (3 Go) : note l'audio reçu, renvoie un texte fixe."""

    def __init__(self) -> None:
        self.recus: list[int] = []

    def transcrire(self, pcm: bytes) -> str:
        self.recus.append(len(pcm))
        return "أنا مطلقة"


def test_whisper_transcrit_la_phrase_entiere_a_la_fin() -> None:
    from sawti.voice.asr import _ReconnaisseurWhisper

    modele = FauxWhisper()
    rec = _ReconnaisseurWhisper(modele)  # type: ignore[arg-type]
    assert rec.accepter(FORT) is None and rec.accepter(FORT) is None  # pas de texte partiel
    assert rec.finir() == Transcription("أنا مطلقة", final=True)
    assert modele.recus == [2 * len(FORT)]
    rec.finir()  # phrase suivante : repart de zéro
    assert modele.recus[-1] == 0


def test_whisper_garde_au_plus_30_secondes() -> None:
    from sawti.voice.asr import WhisperTunisien, _ReconnaisseurWhisper

    modele = FauxWhisper()
    rec = _ReconnaisseurWhisper(modele)  # type: ignore[arg-type]
    for _ in range(400):  # 40 s
        rec.accepter(FORT)
    rec.finir()
    assert modele.recus == [WhisperTunisien.MAX_S * 16_000 * 2]
