"""Dessine les icônes de l'application (public/appli/). Relancer après un changement.

Une bulle de parole claire sur fond vert profond, trois traits de voix : rien qui dise
« droits » ou « femmes » (téléphone partagé). py -3.12 web/scripts/icones_appli.py
"""

from pathlib import Path

from PIL import Image, ImageDraw

VERT, SABLE, TERRE = (19, 48, 42), (246, 241, 232), (196, 85, 59)
SORTIE = Path(__file__).resolve().parents[1] / "public" / "appli"


def dessiner(taille: int, marge_securite: float) -> Image.Image:
    f = 4  # suréchantillonnage, puis réduction : bords lisses
    t = taille * f
    img = Image.new("RGBA", (t, t), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    if marge_securite:  # « maskable » : fond plein, Android découpe la forme
        d.rectangle((0, 0, t, t), fill=VERT)
    else:
        d.rounded_rectangle((0, 0, t - 1, t - 1), radius=int(t * 0.22), fill=VERT)
    zone = t * (1 - 2 * marge_securite) if marge_securite else t * 0.82
    o = (t - zone) / 2
    # Bulle : un disque aplati et une petite queue en bas à droite (lecture de droite à gauche).
    x0, y0, x1, y1 = o + zone * 0.12, o + zone * 0.14, o + zone * 0.88, o + zone * 0.78
    d.ellipse((x0, y0, x1, y1), fill=SABLE)
    d.polygon(
        [
            (o + zone * 0.62, o + zone * 0.70),
            (o + zone * 0.80, o + zone * 0.90),
            (o + zone * 0.76, o + zone * 0.64),
        ],
        fill=SABLE,
    )
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    largeur = zone * 0.075
    for dx, h in ((-0.17, 0.16), (0, 0.30), (0.17, 0.16)):
        x = cx + zone * dx
        d.rounded_rectangle(
            (x - largeur / 2, cy - zone * h / 2, x + largeur / 2, cy + zone * h / 2),
            radius=largeur / 2,
            fill=TERRE,
        )
    return img.resize((taille, taille), Image.LANCZOS)


if __name__ == "__main__":
    SORTIE.mkdir(parents=True, exist_ok=True)
    dessiner(192, 0).save(SORTIE / "icone-192.png")
    dessiner(512, 0).save(SORTIE / "icone-512.png")
    dessiner(512, 0.12).save(SORTIE / "icone-maskable-512.png")
    print("icônes écrites dans", SORTIE)
