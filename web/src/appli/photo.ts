// Prépare la photo prise par le téléphone avant l'envoi : redressée (orientation de l'appareil),
// réduite à 1600 px de côté, en JPEG. Une photo de téléphone (4 à 12 Mo, parfois HEIC) dépasse
// sinon la limite du serveur (8 Mo) et la lecture prend beaucoup plus longtemps.
const COTE_MAX = 1600;

export async function preparerPhoto(fichier: Blob): Promise<Blob> {
  try {
    const image = await createImageBitmap(fichier, { imageOrientation: "from-image" });
    const echelle = Math.min(1, COTE_MAX / Math.max(image.width, image.height));
    const largeur = Math.round(image.width * echelle);
    const hauteur = Math.round(image.height * echelle);
    const toile = document.createElement("canvas");
    toile.width = largeur;
    toile.height = hauteur;
    const ctx = toile.getContext("2d");
    if (!ctx) return fichier;
    ctx.fillStyle = "#fff"; // fond blanc si l'image a de la transparence
    ctx.fillRect(0, 0, largeur, hauteur);
    ctx.drawImage(image, 0, 0, largeur, hauteur);
    image.close();
    const jpeg = await new Promise<Blob | null>((ok) => toile.toBlob(ok, "image/jpeg", 0.85));
    return jpeg ?? fichier;
  } catch {
    return fichier; // format que le navigateur ne sait pas ouvrir : le serveur dira non
  }
}
