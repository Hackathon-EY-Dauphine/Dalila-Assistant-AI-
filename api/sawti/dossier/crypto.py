"""Chiffrement applicatif des colonnes sensibles, empreinte du numéro, hachage du code.

- Colonnes sensibles : AES-256-GCM, nonce aléatoire, et un « contexte » (ex. l'id de
  l'utilisatrice et la clé) lié au chiffré : une valeur recopiée dans une autre ligne
  ne se déchiffre plus.
- Numéro de téléphone : seule son empreinte HMAC-SHA256 est stockée.
- Code à 4 chiffres : scrypt + sel + poivre (le secret HMAC). 10 000 codes possibles :
  le hachage ne suffit pas seul, les essais sont limités (DossierService.lire_dossier).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
from typing import Any

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

_VERSION = b"\x01"  # permet une rotation de clé plus tard


class SecretManquant(RuntimeError):
    pass


def _exiger(secret: str | None, nom: str) -> str:
    if not secret:
        raise SecretManquant(f"{nom} n'est pas défini (voir .env.example)")
    return secret


class Chiffreur:
    def __init__(self, secret: str | None) -> None:
        cle = hashlib.sha256(b"sawti-db-v1:" + _exiger(secret, "SAWTI_DB_ENCRYPTION_KEY").encode())
        self._aes = AESGCM(cle.digest())

    def chiffrer(self, valeur: Any, contexte: str) -> bytes:
        nonce = os.urandom(12)
        donnees = json.dumps(valeur, ensure_ascii=False).encode()
        return _VERSION + nonce + self._aes.encrypt(nonce, donnees, contexte.encode())

    def dechiffrer(self, blob: bytes, contexte: str) -> Any:
        if blob[:1] != _VERSION:
            raise ValueError("version de chiffrement inconnue")
        nonce, chiffre = blob[1:13], blob[13:]
        return json.loads(self._aes.decrypt(nonce, chiffre, contexte.encode()))


# Identifiant d'appareil de l'application mobile : un secret aléatoire tiré par le serveur et
# gardé sur SON téléphone. Il remplace le numéro (que l'application ne connaît pas) ; le préfixe
# le sépare des numéros, qui ne gardent que des chiffres.
PREFIXE_APPAREIL = "appareil:"
_APPAREIL = re.compile(r"appareil:[A-Za-z0-9_-]{40,64}")


def normaliser_telephone(telephone: str) -> str:
    """Forme canonique 216XXXXXXXX (numéros tunisiens à 8 chiffres), ou identifiant d'appareil."""
    if telephone.startswith(PREFIXE_APPAREIL):
        if not _APPAREIL.fullmatch(telephone):
            raise ValueError("identifiant d'appareil invalide")
        return telephone
    chiffres = re.sub(r"\D", "", telephone)
    if chiffres.startswith("00"):
        chiffres = chiffres[2:]
    if len(chiffres) == 8:
        chiffres = "216" + chiffres
    if not re.fullmatch(r"\d{8,15}", chiffres):
        raise ValueError("numéro de téléphone invalide")
    return chiffres


def hmac_telephone(telephone: str, secret: str | None) -> str:
    cle = _exiger(secret, "SAWTI_HMAC_SECRET").encode()
    return hmac.new(cle, normaliser_telephone(telephone).encode(), hashlib.sha256).hexdigest()


def _scrypt(code: str, sel: bytes, poivre: str) -> bytes:
    return hashlib.scrypt((poivre + code).encode(), salt=sel, n=2**14, r=8, p=1, dklen=32)


def hacher_code(code: str, poivre: str | None) -> str:
    if not re.fullmatch(r"\d{4}", code):
        raise ValueError("le code doit avoir 4 chiffres")
    sel = os.urandom(16)
    empreinte = _scrypt(code, sel, _exiger(poivre, "SAWTI_HMAC_SECRET"))
    return f"scrypt${sel.hex()}${empreinte.hex()}"


def verifier_code(code: str, code_hash: str, poivre: str | None) -> bool:
    try:
        algo, sel_hex, empreinte_hex = code_hash.split("$")
    except ValueError:
        return False
    if algo != "scrypt" or not re.fullmatch(r"\d{4}", code):
        return False
    calcule = _scrypt(code, bytes.fromhex(sel_hex), _exiger(poivre, "SAWTI_HMAC_SECRET"))
    return hmac.compare_digest(calcule, bytes.fromhex(empreinte_hex))
