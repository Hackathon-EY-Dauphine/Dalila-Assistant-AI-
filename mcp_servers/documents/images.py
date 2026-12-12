"""Dépôt des photos de courriers : format contrôlé, métadonnées retirées, purge à N heures.

Une photo de téléphone porte souvent sa position GPS (EXIF) : elle est retirée AVANT tout
stockage, donc avant tout envoi à un modèle de vision. Seuls PNG et JPEG sont acceptés,
reconnus à leurs premiers octets (pas à l'extension ni au type annoncé).
"""

from __future__ import annotations

import time
import uuid
from pathlib import Path

from mcp_servers.common import Refus

TAILLE_MAX = 8 * 1024 * 1024
_EXT = {"image/png": "png", "image/jpeg": "jpg"}

# PNG : morceaux de texte et d'EXIF à retirer (le reste est l'image elle-même).
_PNG_METADONNEES = {b"tEXt", b"zTXt", b"iTXt", b"eXIf", b"tIME"}
# JPEG : segments APP1 à APP13 et APP15 (EXIF, XMP, IPTC…), commentaires. On garde APP0
# (JFIF) et APP14 (Adobe, utile au décodage des couleurs).
_JPEG_RETIRES = {*range(0xE1, 0xEE), 0xEF, 0xFE}


def format_image(octets: bytes) -> str | None:
    if octets.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if octets.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    return None


def _png_sans_metadonnees(octets: bytes) -> bytes:
    sortie = bytearray(octets[:8])
    i = 8
    while i + 8 <= len(octets):
        longueur = int.from_bytes(octets[i : i + 4], "big")
        fin = i + 12 + longueur
        if fin > len(octets):
            raise Refus("image PNG tronquée")
        if octets[i + 4 : i + 8] not in _PNG_METADONNEES:
            sortie += octets[i:fin]
        i = fin
    return bytes(sortie)


def _jpeg_sans_metadonnees(octets: bytes) -> bytes:
    sortie = bytearray(octets[:2])  # SOI
    i = 2
    while i + 4 <= len(octets):
        if octets[i] != 0xFF:
            raise Refus("image JPEG illisible")
        marqueur = octets[i + 1]
        if marqueur == 0xDA:  # début des données de l'image : tout le reste est gardé
            sortie += octets[i:]
            return bytes(sortie)
        longueur = int.from_bytes(octets[i + 2 : i + 4], "big")
        fin = i + 2 + longueur
        if marqueur not in _JPEG_RETIRES:
            sortie += octets[i:fin]
        i = fin
    raise Refus("image JPEG tronquée")


def sans_metadonnees(octets: bytes, mime: str) -> bytes:
    return _png_sans_metadonnees(octets) if mime == "image/png" else _jpeg_sans_metadonnees(octets)


def image_id_valide(image_id: str) -> str:
    try:
        return uuid.UUID(image_id).hex
    except (ValueError, AttributeError, TypeError):
        raise Refus("identifiant de document invalide") from None


class DepotDocuments:
    def __init__(self, dossier: Path, retention_heures: float = 24) -> None:
        self.dossier = dossier
        self.retention_s = retention_heures * 3600

    def deposer(self, octets: bytes) -> str:
        if len(octets) > TAILLE_MAX:
            raise Refus(f"image trop lourde (> {TAILLE_MAX // (1024 * 1024)} Mo)")
        mime = format_image(octets)
        if mime is None:
            raise Refus("format refusé : PNG ou JPEG seulement")
        propre = sans_metadonnees(octets, mime)
        self.purger()
        self.dossier.mkdir(parents=True, exist_ok=True)
        image_id = uuid.uuid4().hex
        (self.dossier / f"{image_id}.{_EXT[mime]}").write_bytes(propre)
        return image_id

    def lire(self, image_id: str) -> tuple[bytes, str]:
        image_id = image_id_valide(image_id)
        self.purger()
        for mime, ext in _EXT.items():
            chemin = self.dossier / f"{image_id}.{ext}"
            if chemin.is_file():
                return chemin.read_bytes(), mime
        raise Refus("document introuvable ou déjà effacé (les photos sont gardées 24 h)")

    def supprimer(self, image_id: str) -> bool:
        """« Efface tout » : la photo part tout de suite, sans attendre la purge."""
        image_id = image_id_valide(image_id)
        trouve = False
        for ext in _EXT.values():
            chemin = self.dossier / f"{image_id}.{ext}"
            if chemin.is_file():
                chemin.unlink(missing_ok=True)
                trouve = True
        return trouve

    def purger(self) -> int:
        if not self.dossier.is_dir():
            return 0
        limite = time.time() - self.retention_s
        n = 0
        for f in self.dossier.iterdir():
            if f.suffix in (".png", ".jpg") and f.stat().st_mtime < limite:
                f.unlink(missing_ok=True)
                n += 1
        return n
