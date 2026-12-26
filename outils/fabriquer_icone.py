"""Dessine overdomo/icone.ico dans le style des programmes Over : plaque rouge et or, lumière cyan.

Nécessite Pillow : python outils/fabriquer_icone.py
"""

from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter

ICONE = Path(__file__).resolve().parent.parent / "overdomo" / "icone.ico"
TAILLES = (256, 128, 64, 48, 40, 32, 24, 20, 16)
S = 1024  # dessinée en grand, puis réduite : bords bien lisses

ROUGE_SOMBRE, ROUGE, JOINT, JOINT_CLAIR = (70, 6, 10), (214, 44, 44), (40, 2, 6), (255, 120, 110)
OR_SOMBRE, OR, OR_CLAIR = (130, 84, 18), (232, 172, 52), (255, 226, 140)
CYAN_SOMBRE, CYAN, CYAN_CLAIR = (18, 96, 132), (90, 220, 255), (225, 252, 255)
NOIR, BLANC = (0, 0, 0), (255, 255, 255)


def degrade(haut, bas, y1=0, y2=S):
    ligne = Image.new("RGB", (1, S))
    for y in range(S):
        p = min(1, max(0, (y - y1) / (y2 - y1)))
        ligne.putpixel((0, y), tuple(round(a + (b - a) * p) for a, b in zip(haut, bas)))
    return ligne.resize((S, S))


def masque(dessin):
    image = Image.new("L", (S, S), 0)
    dessin(ImageDraw.Draw(image))
    return image


def boite(x1, y1, x2, y2, rayon):
    return masque(lambda d: d.rounded_rectangle((x1, y1, x2, y2), radius=rayon, fill=255))


def arrondi(points, rayon):
    """Polygone aux coins arrondis, agrandi de « rayon »."""
    def dessin(d):
        d.polygon(points, fill=255)
        d.line([*points, points[0]], fill=255, width=2 * rayon)
        for x, y in points:
            d.ellipse((x - rayon, y - rayon, x + rayon, y + rayon), fill=255)
    return masque(dessin)


def remplir(image, couleur, forme, opacite=1.0):
    calque = Image.new("RGB", (S, S), couleur) if isinstance(couleur, tuple) else couleur.copy()
    calque.putalpha(forme.point(lambda v: min(255, int(v * opacite))))
    image.alpha_composite(calque)


def halo(image, forme, couleur, rayon, opacite, limite):
    flou = forme.filter(ImageFilter.GaussianBlur(rayon))
    remplir(image, couleur, ImageChops.multiply(flou, limite), opacite)


PLAQUE = boite(84, 84, S - 84, S - 100, 160)


def armure():
    """Plaque commune à tous les programmes Over."""
    image = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    remplir(image, NOIR, boite(60, 84, S - 60, S - 36, 210).filter(ImageFilter.GaussianBlur(26)), 0.55)
    remplir(image, degrade(OR_CLAIR, OR_SOMBRE), boite(40, 40, S - 40, S - 56, 200))
    remplir(image, degrade(ROUGE, ROUGE_SOMBRE), PLAQUE)
    moitie = ((84, 330), (300, 330), (380, 250)), ((84, 720), (260, 720), (330, 790))
    lignes = [*moitie, *([(S - x, y) for x, y in ligne] for ligne in moitie)]
    joints = masque(lambda d: [d.line(ligne, fill=255, width=14, joint="curve") for ligne in lignes])
    joints = ImageChops.multiply(joints, PLAQUE)
    remplir(image, JOINT, joints)
    remplir(image, JOINT_CLAIR, ImageChops.offset(joints, 0, 6), 0.16)
    reflet = masque(lambda d: d.ellipse((-200, -520, S + 200, 430), fill=95))
    remplir(image, BLANC, ImageChops.multiply(reflet, PLAQUE).filter(ImageFilter.GaussianBlur(18)))
    remplir(image, OR_SOMBRE, masque(
        lambda d: d.rounded_rectangle((84, 84, S - 84, S - 100), radius=160, outline=255, width=10)))
    return image


def maison(image):
    contour = [(512, 196), (826, 474), (742, 474), (742, 800), (282, 800), (282, 474), (198, 474)]
    dehors = arrondi(contour, 34)
    vitre = arrondi([(512, 254), (728, 446), (728, 786), (296, 786), (296, 446)], 10)
    halo(image, dehors, NOIR, 24, 0.9, PLAQUE)
    remplir(image, degrade(OR_CLAIR, OR_SOMBRE, 160, 840), dehors)
    remplir(image, degrade((14, 34, 48), (4, 10, 16), 240, 800), vitre)
    # Ampoule allumée
    x, y, r = 512, 500, 128
    verre = ImageChops.lighter(
        masque(lambda d: d.ellipse((x - r, y - r, x + r, y + r), fill=255)),
        arrondi([(x - 92, y + 74), (x + 92, y + 74), (x + 46, y + 156), (x - 46, y + 156)], 12))
    halo(image, verre, CYAN, 46, 1.0, vitre)
    halo(image, verre, CYAN, 16, 1.0, vitre)
    remplir(image, degrade(CYAN_CLAIR, CYAN, y - r, y + 180), verre)
    filament = [(x - 48, y + 6), (x - 20, y + 48), (x, y + 6), (x + 20, y + 48), (x + 48, y + 6)]
    remplir(image, CYAN_SOMBRE, masque(lambda d: d.line(filament, fill=255, width=16, joint="curve")), 0.75)
    for haut, demi in ((y + 184, 58), (y + 226, 44)):
        remplir(image, degrade(OR_CLAIR, OR, haut, haut + 30), boite(x - demi, haut, x + demi, haut + 30, 14))


if __name__ == "__main__":
    dessin = armure()
    maison(dessin)
    images = [dessin.resize((t, t), Image.Resampling.LANCZOS) for t in TAILLES]
    images[0].save(ICONE, sizes=[(t, t) for t in TAILLES], append_images=images[1:])
    print(ICONE)
