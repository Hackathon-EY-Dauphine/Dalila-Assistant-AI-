"""Régénère les PDF de test de l'importeur. CONTENU FICTIF : ce ne sont pas des lois.

- ar_texte.pdf : imprimé par Edge (headless) depuis ar_texte.html ; couche texte arabe réelle.
  Commande : msedge --headless --no-pdf-header-footer --print-to-pdf=ar_texte.pdf ar_texte.html
- ar_scan.pdf : pages-images (aucune couche texte), comme un document scanné. Rendu par
  Pillow (libraqm pour la mise en forme arabe), police Arial de Windows.

Ces fixtures servent aux tests techniques ; elles ne prouvent rien sur la qualité de
l'extraction d'un vrai Journal officiel.

Usage : py -3.12 -I tests/fixtures/importer/generer_fixtures.py
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ICI = Path(__file__).resolve().parent
POLICE = "C:/Windows/Fonts/arial.ttf"

PAGE_SCAN = [
    "نص تجريبي للاختبار فقط",
    "الفصل 7 : لكل طرف الحق في الإعلام.",
    "الفصل 8 : تحسب الآجال بالأيام.",
]


def page_image(lignes: list[str]) -> Image.Image:
    img = Image.new("L", (1700, 900), 255)
    d = ImageDraw.Draw(img)
    police = ImageFont.truetype(POLICE, 44)
    for i, ligne in enumerate(lignes):
        # direction rtl : libraqm met en forme et ordonne le texte arabe.
        d.text((1600, 80 + i * 110), ligne, font=police, fill=0, anchor="ra", direction="rtl")
    return img


def main() -> None:
    page_image(PAGE_SCAN).save(ICI / "ar_scan.pdf", resolution=200)


if __name__ == "__main__":
    main()
