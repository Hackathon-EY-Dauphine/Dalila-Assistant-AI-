"""Télécharge les modèles vocaux dans models/ (ignoré par Git), avec contrôle SHA-256.

Sources autorisées seulement : huggingface.co et les dépôts officiels (CLAUDE.md).

- ASR  : Whisper tunisien, huggingface.co/TuniSpeech-AI/whisper-tunisian-dialect,
         CC-BY-NC-4.0 (démo/recherche), safetensors seulement (≈ 3,1 Go), puis converti
         localement en CTranslate2 int8 pour faster-whisper
- ASR  : LinTO ASR ar-tn 0.1 (Vosk, repli), huggingface.co/linagora/linto-asr-ar-tn-0.1, Apache-2.0
- VAD  : Silero VAD (ONNX), github.com/snakers4/silero-vad, MIT

Lancer depuis la racine :  py -3.12 scripts/download_models.py [--leger]
  --leger : version « android » de LinTO (166 Mo au lieu de 542 Mo, un peu moins précise).
  --sans-whisper : ne pas télécharger Whisper (3,1 Go).
"""

from __future__ import annotations

import argparse
import hashlib
import shutil
import sys
import urllib.request
import zipfile
from pathlib import Path

RACINE = Path(__file__).resolve().parents[1]
MODELES = RACINE / "models"

LINTO = "https://huggingface.co/linagora/linto-asr-ar-tn-0.1/resolve/main/"
LINTO_ZIPS = {
    # nom du zip -> SHA-256 publié par Hugging Face (LFS)
    "vosk-model.zip": "64e999b1bc27237e714ff6650fc7bd86d5ce10eb8d410c3495f46496da5d577d",
    "android-model.zip": "91811df61515172420c583bb901cd6c4c200a6e4fdf3437f539f5dcf851cbd29",
}
LINTO_DIR = MODELES / "linto-asr-ar-tn-0.1"

SILERO_TAG = "v6.3"
SILERO = (
    f"https://raw.githubusercontent.com/snakers4/silero-vad/{SILERO_TAG}"
    "/src/silero_vad/data/silero_vad.onnx"
)
SILERO_FICHIER = MODELES / "silero_vad.onnx"


def telecharger(url: str, cible: Path) -> str:
    """Télécharge url dans cible, renvoie le SHA-256."""
    h = hashlib.sha256()
    tmp = cible.with_suffix(cible.suffix + ".part")
    with urllib.request.urlopen(url) as r, tmp.open("wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        lu = 0
        while bloc := r.read(1 << 20):
            f.write(bloc)
            h.update(bloc)
            lu += len(bloc)
            if total:
                print(f"\r  {cible.name} : {lu * 100 // total} %", end="", flush=True)
    print()
    tmp.replace(cible)
    return h.hexdigest()


def linto(leger: bool) -> None:
    if (LINTO_DIR / "am").is_dir() or (LINTO_DIR / "final.mdl").exists():
        print(f"LinTO déjà présent : {LINTO_DIR}")
        return
    nom = "android-model.zip" if leger else "vosk-model.zip"
    zip_ = MODELES / nom
    if not zip_.exists() or _sha256(zip_) != LINTO_ZIPS[nom]:
        print(f"LinTO : {nom}")
        sha = telecharger(LINTO + nom, zip_)
        if sha != LINTO_ZIPS[nom]:
            zip_.unlink()
            sys.exit(f"SHA-256 inattendu pour {nom} : {sha}")
    extraction = MODELES / "_linto_tmp"
    shutil.rmtree(extraction, ignore_errors=True)
    with zipfile.ZipFile(zip_) as z:
        for membre in z.namelist():  # pas de chemin qui sort du dossier
            if Path(membre).is_absolute() or ".." in Path(membre).parts:
                sys.exit(f"chemin refusé dans le zip : {membre}")
        z.extractall(extraction)
    # Le zip contient un dossier racine : on le renomme en LINTO_DIR.
    contenu = [p for p in extraction.iterdir()]
    source = contenu[0] if len(contenu) == 1 and contenu[0].is_dir() else extraction
    shutil.rmtree(LINTO_DIR, ignore_errors=True)
    shutil.move(str(source), LINTO_DIR)
    shutil.rmtree(extraction, ignore_errors=True)
    zip_.unlink()
    print(f"LinTO prêt : {LINTO_DIR}")


WHISPER_DEPOT = "TuniSpeech-AI/whisper-tunisian-dialect"
WHISPER_DIR = MODELES / "whisper-tunisian-dialect"
WHISPER_CT2_DIR = MODELES / "whisper-tunisian-dialect-ct2"  # ce que charge l'API


def whisper() -> None:
    """Uniquement depuis huggingface.co (jamais huggingpeers.co), et seulement les poids
    safetensors + la configuration : aucun fichier .bin (pickle, qui peut exécuter du code)."""
    if (WHISPER_CT2_DIR / "model.bin").exists():
        print(f"Whisper déjà présent : {WHISPER_CT2_DIR}")
        return
    try:
        from huggingface_hub import snapshot_download
    except ImportError:
        sys.exit('Whisper : installer les dépendances avec  pip install -e ".[whisper]"')
    print(f"Whisper : {WHISPER_DEPOT} (≈ 3,1 Go)")
    if not (WHISPER_DIR / "model.safetensors").exists():
        snapshot_download(
            WHISPER_DEPOT,
            endpoint="https://huggingface.co",
            local_dir=WHISPER_DIR,
            allow_patterns=["*.json", "*.safetensors", "README.md"],
        )
    # Conversion locale en CTranslate2 int8 (faster-whisper) : 2 Go au lieu de 6, bien plus rapide.
    import ctranslate2.converters

    print("Whisper : conversion en int8 (CTranslate2)")
    convertisseur = ctranslate2.converters.TransformersConverter(
        str(WHISPER_DIR), copy_files=["tokenizer.json"]
    )
    convertisseur.convert(str(WHISPER_CT2_DIR), quantization="int8", force=True)
    print(f"Whisper prêt : {WHISPER_CT2_DIR}")


def silero() -> None:
    if SILERO_FICHIER.exists():
        print(f"Silero VAD déjà présent : {SILERO_FICHIER}")
        return
    print(f"Silero VAD {SILERO_TAG}")
    sha = telecharger(SILERO, SILERO_FICHIER)
    print(f"Silero VAD prêt : {SILERO_FICHIER} (sha256 {sha})")


def _sha256(chemin: Path) -> str:
    h = hashlib.sha256()
    with chemin.open("rb") as f:
        while bloc := f.read(1 << 20):
            h.update(bloc)
    return h.hexdigest()


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--leger", action="store_true", help="LinTO version android (166 Mo)")
    p.add_argument("--sans-whisper", action="store_true", help="ne pas télécharger Whisper")
    args = p.parse_args()
    MODELES.mkdir(exist_ok=True)
    silero()
    linto(args.leger)
    if not args.sans_whisper:
        whisper()


if __name__ == "__main__":
    main()
