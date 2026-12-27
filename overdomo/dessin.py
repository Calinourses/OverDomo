"""Éléments dessinés de la fenêtre : menu latéral, en-tête, cartes, voyants et boutons biseautés."""

import math
import colorsys
import tkinter
from bisect import bisect
from functools import lru_cache
from tkinter import font as polices

import customtkinter as ctk
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageOps, ImageTk

from . import config

POLICE, ICONES = "Segoe UI", "Segoe MDL2 Assets"
SON, LAMPE, ROUAGE, TELE, MAISON = "\ue767", "\uea80", "\ue713", "\ue7f4", "\ue80f"
REGLER, CHEVRON, CRAYON = "\ue9e9", "\ue76c", "\ue70f"
ARTISTE, NOTE, LISTE, ACTUALISER = "\ue77b", "\ue8d6", "\ue8fd", "\ue72c"
LECTURE, RADIO, MICRO, ETOILE, ETOILE_PLEINE, RETOUR = "\ue768", "\uec05", "\ue720", "\ue734", "\ue735", "\ue76b"
PRISE, CLIM = "prise", "clim"  # absentes de la police : dessinées
F = 3  # dessiné plus grand puis réduit, pour des bords lisses


def rvb(couleur):
    return tuple(bytes.fromhex(couleur[1:]))


def vert(theme):
    return "#107C10" if theme.clair else "#35D66B"


def echelle(element):
    return ctk.ScalingTracker.get_widget_scaling(element)


def couleur_de(parent):
    """Couleur réellement visible derrière un élément."""
    while parent is not None:
        if isinstance(parent, Tuile):
            return parent.theme.panneau
        try:
            couleur = parent.cget("fg_color")
        except (tkinter.TclError, ValueError, AttributeError):
            return parent.cget("bg")
        if couleur != "transparent":
            return couleur[0] if isinstance(couleur, (list, tuple)) else couleur
        parent = parent.master
    return "#000000"


def _contour(w, h, marge, grand, petit):
    x1, y1, x2, y2 = marge, marge, w - marge, h - marge
    return [(x1 + grand, y1), (x2 - petit, y1), (x2, y1 + petit), (x2, y2 - grand), (x2 - grand, y2),
            (x1 + petit, y2), (x1, y2 - petit), (x1, y1 + grand)]


def _masque(taille, points, trait=0):
    m = Image.new("L", taille, 0)
    d = ImageDraw.Draw(m)
    if trait:
        d.line([*points, points[0], points[1]], fill=255, width=trait, joint="curve")
    else:
        d.polygon(points, fill=255)
    return m


def _vertical(taille, haut, bas):
    return ImageOps.colorize(Image.linear_gradient("L").resize(taille), rvb(haut), rvb(bas))


def _attenuer(masque, part):
    return masque.point(lambda v: int(v * part))


@lru_cache(4)
def _coins(taille):
    """Clair dans deux coins opposés, sombre entre les deux."""
    n = 48
    m = Image.new("L", (n, n))
    m.putdata([int(255 * abs((x + y) / (n - 1) - 1) ** 1.4) for y in range(n) for x in range(n)])
    return m.resize(taille)


@lru_cache(160)
def image_bouton(w, h, fond, haut, bas, bord):
    taille = w * F, h * F
    image = Image.new("RGB", taille, rvb(fond))
    points = _contour(*taille, F, h * F // 3, F * 3)
    image.paste(_vertical(taille, haut, bas), (0, 0), _masque(taille, points))
    image.paste(rvb(bord), (0, 0), _masque(taille, points, F + 1))
    return image.resize((w, h), Image.Resampling.LANCZOS)


def _medaillon(image, cx, cy, r, theme, vif):
    halo = Image.new("L", image.size, 0)
    ImageDraw.Draw(halo).ellipse((cx - r, cy - r, cx + r, cy + r), outline=255, width=max(2, r // 6))
    image.paste(rvb(theme.titre), (0, 0), _attenuer(halo.filter(ImageFilter.GaussianBlur(r / 5)), 0.9 if vif else 0.45))
    d = ImageDraw.Draw(image)
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=rvb(theme.fond), outline=rvb(theme.titre), width=max(2, r // 14))
    d.ellipse((cx - r * 0.86, cy - r * 0.86, cx + r * 0.86, cy + r * 0.86),
              outline=rvb(theme.melange(theme.titre, 0.35)), width=max(1, r // 28))


@lru_cache(24)
def image_tuile(w, h, s, theme, fond, vif, survol):
    k = 2
    taille = w * k, h * k
    image = Image.new("RGB", taille, rvb(fond))
    points = _contour(*taille, 4 * k, int(16 * s) * k, int(5 * s) * k)
    corps, bord = _masque(taille, points), _masque(taille, points, 3)
    or_ = Image.new("RGB", taille, rvb(theme.titre))
    # Halo du bord, puis panneau éclairé par la gauche.
    image.paste(or_, (0, 0), _attenuer(ImageChops.multiply(bord.filter(ImageFilter.GaussianBlur(5)), _coins(taille)), 0.9))
    image.paste(rvb(theme.panneau), (0, 0), corps)
    lueur = Image.new("L", taille, 0)
    r = int(70 * s) * k
    ImageDraw.Draw(lueur).ellipse((-r // 3, h * k // 2 - r, r * 5 // 3, h * k // 2 + r), fill=90 if vif else 40)
    image.paste(or_, (0, 0), ImageChops.multiply(lueur.filter(ImageFilter.GaussianBlur(r / 3)), corps))
    sombre = Image.new("RGB", taille, rvb(theme.melange(theme.titre, 0.8 if survol else 0.3)))
    image.paste(Image.composite(or_, sombre, _coins(taille)), (0, 0), bord)
    _medaillon(image, int(38 * s) * k, h * k // 2, int(22 * s) * k, theme, vif)
    return image.resize((w, h), Image.Resampling.LANCZOS)


@lru_cache(32)
def image_interrupteur(w, h, theme, etat, fond):
    """etat : True, False, ou None s'il est inconnu."""
    image = Image.new("RGB", (w * F, h * F), rvb(fond))
    d = ImageDraw.Draw(image)
    teinte = vert(theme) if etat else theme.pale
    d.rounded_rectangle((F, F, (w - 1) * F, (h - 1) * F), h * F // 2, fill=rvb(theme.melange(teinte, 0.45 if etat else 0.12)),
                        outline=rvb(teinte), width=F)
    r = h * F * 0.31
    x = {True: w - h / 2, False: h / 2, None: w / 2}[etat] * F
    d.ellipse((x - r, h * F / 2 - r, x + r, h * F / 2 + r), fill=(255, 255, 255) if etat else rvb(teinte))
    return image.resize((w, h), Image.Resampling.LANCZOS)


@lru_cache(16)
def image_medaillon(cote, theme, fond, vif):
    image = Image.new("RGB", (cote * F, cote * F), rvb(fond))
    _medaillon(image, cote * F // 2, cote * F // 2, int(cote * F * 0.4), theme, vif)
    return image.resize((cote, cote), Image.Resampling.LANCZOS)


def _lignes_lumineuses(image, theme, lignes, largeur):
    trace = Image.new("L", image.size, 0)
    d = ImageDraw.Draw(trace)
    for ligne in lignes:
        d.line(ligne, fill=255, width=largeur, joint="curve")
    image.paste(rvb(theme.action), (0, 0), _attenuer(trace.filter(ImageFilter.GaussianBlur(largeur * 4)), 0.9))
    image.paste(rvb(theme.melange(theme.action, 0.75)), (0, 0), trace)


@lru_cache(8)
def image_entete(w, h, theme):
    image = Image.new("RGB", (w, h), rvb(theme.fond))
    voile = Image.linear_gradient("L").rotate(90).resize((w, h))
    image.paste(rvb(theme.melange(theme.action, 0.35)), (0, 0), _attenuer(voile, 0.7))
    droite = [[(w - a * h, -4), (w - (a + 1.1) * h, h - 6), (w - (a + 4) * h, h - 6)] for a in (0.6, 1.0)]
    _lignes_lumineuses(image, theme, [droite[0], [(w * 0.35, 3), (w - 2.2 * h, 3), (w - 1.9 * h, h * 0.25), (w, h * 0.25)]], 2)
    ImageDraw.Draw(image).line((0, h - 1, w, h - 1), fill=rvb(theme.melange(theme.action, 0.6)))
    return image


def _reacteur(cote, theme):
    n = cote * 2
    image, c = Image.new("RGBA", (n, n), (0, 0, 0, 0)), n / 2
    d = ImageDraw.Draw(image)

    def rond(part, **options):
        r = c * part
        d.ellipse((c - r, c - r, c + r, c + r), **options)

    rond(0.80, fill=rvb(theme.melange(theme.titre, 0.35)), outline=rvb(theme.titre), width=n // 60)
    rond(0.70, fill=rvb(theme.fond), outline=rvb(theme.melange(theme.titre, 0.6)), width=n // 120)
    r = c * 0.62
    for i in range(10):
        d.arc((c - r, c - r, c + r, c + r), i * 36 + 4, i * 36 + 32, fill=rvb(theme.actif), width=n // 11)
    rond(0.34, fill=rvb(theme.melange(theme.actif, 0.35)), outline=rvb(theme.titre), width=n // 80)
    rond(0.22, fill=rvb(theme.actif))
    halo = image.getchannel("A").point(lambda v: 0)
    ImageDraw.Draw(halo).ellipse((c * 0.4, c * 0.4, c * 1.6, c * 1.6), fill=170)
    lueur = Image.new("RGBA", (n, n), (*rvb(theme.actif), 0))
    lueur.putalpha(halo.filter(ImageFilter.GaussianBlur(n / 9)))
    lueur.alpha_composite(image)
    blanc = Image.new("L", (n, n), 0)
    ImageDraw.Draw(blanc).ellipse((c * 0.86, c * 0.86, c * 1.14, c * 1.14), fill=255)
    lueur.paste((255, 255, 255, 255), (0, 0), blanc.filter(ImageFilter.GaussianBlur(n / 40)))
    return lueur.resize((cote, cote), Image.Resampling.LANCZOS)


@lru_cache(8)
def image_barre(w, h, bas_menu, theme):
    image = Image.new("RGB", (w, h), rvb(theme.fond))
    voile = Image.linear_gradient("L").resize((w, h))
    image.paste(rvb(theme.melange(theme.action, 0.4)), (0, 0), voile)
    place = h - bas_menu
    if place > w * 0.6:
        _lignes_lumineuses(image, theme, [
            [(-4, bas_menu + 14), (w * 0.3, bas_menu + 14), (w * 0.45, bas_menu + 34), (w + 4, bas_menu + 34)],
            [(-4, h - 30), (w * 0.2, h - 30), (w * 0.35, h - 8), (w + 4, h - 8)]], 2)
        decor = _decor(w, place) or _reacteur(int(min(w, place) * 0.86), theme)
        image.paste(decor, ((w - decor.width) // 2, h - decor.height if decor.width == w else
                            bas_menu + (place - decor.height) // 2), decor)
    ImageDraw.Draw(image).line((w - 1, 0, w - 1, h), fill=rvb(theme.melange(theme.action, 0.7)))
    return image


def _decor(w, place):
    """Image personnelle facultative (decor.png dans le dossier des réglages)."""
    try:
        image = Image.open(config.DOSSIER / "decor.png").convert("RGBA")
        image = image.resize((w, round(image.height * w / image.width)), Image.Resampling.LANCZOS)
        return image.crop((0, 0, w, min(place, image.height)))
    except (OSError, ValueError):
        return None


def enregistrer_decor(chemin):
    """Copie l'image choisie, réduite, dans le dossier des réglages."""
    with Image.open(chemin) as image:
        image = ImageOps.exif_transpose(image).convert("RGBA")
    image.thumbnail((600, 1600))
    config.DOSSIER.mkdir(parents=True, exist_ok=True)
    image.save(config.DOSSIER / "decor.png")
    image_barre.cache_clear()


def dessiner_icone(toile, x, y, taille, icone, couleur, etiquette="dessin"):
    if icone == PRISE:
        u, e = taille / 20, max(2, round(taille / 11))
        for dx in (-4, 4):
            toile.create_line(x + dx * u, y - 9 * u, x + dx * u, y - 3 * u, fill=couleur, width=e, capstyle="round", tags=etiquette)
        toile.create_polygon(x - 7 * u, y - 3 * u, x + 7 * u, y - 3 * u, x + 7 * u, y + u, x + 3 * u, y + 5 * u,
                             x - 3 * u, y + 5 * u, x - 7 * u, y + u, fill=couleur, tags=etiquette)
        toile.create_line(x, y + 5 * u, x, y + 10 * u, fill=couleur, width=e, capstyle="round", tags=etiquette)
    elif icone == CLIM:
        u, e = taille / 20, max(2, round(taille / 12))
        toile.create_rectangle(x - 10 * u, y - 8 * u, x + 10 * u, y, outline=couleur, width=e, tags=etiquette)
        toile.create_line(x - 6 * u, y - 3 * u, x + 6 * u, y - 3 * u, fill=couleur, width=e, tags=etiquette)
        for dx in (-6, 0, 6):
            toile.create_line(x + dx * u, y + 3 * u, x + (dx - 1.5) * u, y + 5.5 * u, x + (dx + 1) * u, y + 9 * u,
                              fill=couleur, width=e, smooth=True, capstyle="round", tags=etiquette)
    else:
        toile.create_text(x, y, text=icone, font=(ICONES, -round(taille)), fill=couleur, tags=etiquette)


def dessiner_voyant(toile, droite, y, s, theme, texte, couleur, fond):
    """Pastille « ● ON », alignée à droite ; renvoie sa largeur."""
    fonte = police(toile, 11 * s, True)
    h = round(24 * s)
    w = fonte.measure(texte) + round(34 * s)
    x = droite - w
    image = Image.new("RGB", (w * F, h * F), rvb(fond))
    ImageDraw.Draw(image).rounded_rectangle((F, F, (w - 1) * F, (h - 1) * F), h * F // 2, fill=rvb(theme.fond),
                                            outline=rvb(couleur), width=F)
    r = 4 * s * F
    cx, cy = 14 * s * F, h * F / 2
    ImageDraw.Draw(image).ellipse((cx - r, cy - r, cx + r, cy + r), fill=rvb(couleur))
    toile.image_voyant = ImageTk.PhotoImage(image.resize((w, h), Image.Resampling.LANCZOS), master=toile)
    toile.create_image(x, y, image=toile.image_voyant, anchor="nw", tags="dessin")
    toile.create_text(x + round(23 * s), y + h // 2, text=texte, anchor="w", font=fonte,
                      fill=couleur if couleur != theme.pale else theme.pale, tags="dessin")
    return w


def police(element, taille, gras=False):
    """Police de Tk, créée une seule fois par fenêtre."""
    racine = element._root()
    connues = racine.__dict__.setdefault("_polices", {})
    cle = round(taille), gras
    if cle not in connues:
        connues[cle] = polices.Font(root=racine, family=POLICE, size=-cle[0], weight="bold" if gras else "normal")
    return connues[cle]


def raccourcir(texte, fonte, largeur):
    if fonte.measure(texte) <= largeur:
        return texte
    while texte and fonte.measure(texte + "…") > largeur:
        texte = texte[:-1]
    return texte.rstrip() + "…"


class Bouton(tkinter.Canvas):
    """Bouton biseauté, avec les mêmes méthodes qu'un CTkButton (configure, cget, invoke)."""

    def __init__(self, parent, theme, text="", command=None, principal=False, width=96, height=34, state="normal",
                 icone=None):
        self._theme, self._principal, self._icone = theme, principal, icone
        self._reglages = {"text": text, "command": command, "state": state}
        self._survol, self._mini = False, width
        super().__init__(parent, highlightthickness=0, bd=0, bg=couleur_de(parent), cursor="hand2")
        self._s = echelle(parent)
        self._police = police(self, 13 * self._s, principal)
        self._h = round(height * self._s)
        self._peindre()
        self.bind("<Enter>", lambda _: self._survoler(True), add="+")
        self.bind("<Leave>", lambda _: self._survoler(False), add="+")
        self.bind("<ButtonRelease-1>", self._relacher)

    def _survoler(self, oui):
        self._survol = oui
        self._peindre()

    def _relacher(self, e):
        if 0 <= e.x < self.winfo_width() and 0 <= e.y < self.winfo_height():
            self.invoke()

    def _peindre(self):
        t, texte, actif = self._theme, self._reglages["text"], self._reglages["state"] == "normal"
        survol = self._survol and actif
        if self._principal and actif:
            haut, bas = t.melange(t.action, 1.0 if survol else 0.85), t.melange(t.action, 0.7 if survol else 0.45)
            bord = t.action
        else:
            haut, bas = t.melange(t.bordure, 0.9 if survol else 0.35), t.melange(t.bordure, 0.5 if survol else 0.1)
            bord = t.melange(t.titre, (0.95 if survol else 0.6) if actif else 0.25)
        place_icone = round(20 * self._s) if self._icone else 0
        w = max(round(self._mini * self._s), self._police.measure(texte) + place_icone + round(26 * self._s))
        super().configure(width=w, height=self._h)
        self._image = ImageTk.PhotoImage(image_bouton(w, self._h, super().cget("bg"), haut, bas, bord), master=self)
        self.delete("all")
        self.create_image(0, 0, image=self._image, anchor="nw")
        clair = "#FFFFFF" if self._principal and actif else t.texte if actif else t.pale
        debut = (w - self._police.measure(texte) - (place_icone if texte else 0)) / 2
        if self._icone:
            dessiner_icone(self, debut + 7 * self._s if texte else w / 2, self._h / 2, 14 * self._s, self._icone, clair)
        self.create_text(debut + (place_icone if texte else 0), self._h / 2, text=texte, font=self._police, fill=clair, anchor="w")

    def configure(self, **options):
        siens = {k: options.pop(k) for k in ("text", "command", "state") if k in options}
        if options:
            super().configure(**options)
        if siens and any(self._reglages[k] != v for k, v in siens.items()):
            self._reglages.update(siens)
            self._peindre()

    def cget(self, cle):
        return self._reglages[cle] if cle in self._reglages else super().cget(cle)

    def invoke(self):
        if self._reglages["state"] == "normal" and self._reglages["command"]:
            self._reglages["command"]()


class _Toile(tkinter.Canvas):
    """Toile redessinée quand sa taille change."""

    def __init__(self, parent, theme, hauteur, largeur=200):
        super().__init__(parent, highlightthickness=0, bd=0, bg=couleur_de(parent))
        self.theme, self.s = theme, echelle(parent)
        super().configure(height=round(hauteur * self.s), width=round(largeur * self.s))
        self._taille = None
        self.bind("<Configure>", self._change)

    def _change(self, e):
        if (e.width, e.height) != self._taille and e.width > 20 and e.height > 20:
            self._taille = e.width, e.height
            self.peindre()

    def peindre(self):
        if self._taille:
            self.delete("dessin")
            self.dessiner(*self._taille)

    def fond(self, image):
        self._image = ImageTk.PhotoImage(image, master=self)
        self.create_image(0, 0, image=self._image, anchor="nw", tags="dessin")

    def police(self, taille, style="normal"):
        return (POLICE, -round(taille * self.s), style)


class Interrupteur(tkinter.Canvas):
    """Interrupteur seul."""

    def __init__(self, parent, theme, command, hauteur=30):
        s = echelle(parent)
        self._theme, self.invoke, self.allume = theme, command, None
        self._dim = round(hauteur * 1.8 * s), round(hauteur * s)
        super().__init__(parent, highlightthickness=0, bd=0, bg=couleur_de(parent), cursor="hand2",
                         width=self._dim[0], height=self._dim[1])
        self.bind("<ButtonRelease-1>", lambda e: 0 <= e.x < self.winfo_width() and 0 <= e.y < self.winfo_height()
                  and self.invoke())
        self._peindre()

    def _peindre(self):
        self._image = ImageTk.PhotoImage(image_interrupteur(
            *self._dim, self._theme, self.allume, self.cget("bg")), master=self)
        self.delete("all")
        self.create_image(0, 0, image=self._image, anchor="nw")

    def montrer(self, allume):
        if allume != self.allume:
            self.allume = allume
            self._peindre()


@lru_cache(4)
def image_roue(cote, fond):
    """Anneau des teintes autour d'un disque qui va du blanc (centre) à la couleur pure (bord)."""
    r = cote / 2
    image = Image.new("RGB", (cote, cote))
    pixels = image.load()
    for y in range(cote):
        for x in range(cote):
            dx, dy = x + 0.5 - r, r - y - 0.5
            force = 1 if (d := math.hypot(dx, dy)) > r * Roue.LIMITE else min(1, d / (r * Roue.DISQUE))
            c = colorsys.hsv_to_rgb(math.atan2(dy, dx) / math.tau % 1, force, 1)
            pixels[x, y] = tuple(round(255 * v) for v in c)
    masque = Image.new("L", (cote * F, cote * F))
    d = ImageDraw.Draw(masque)
    for rayon, plein in ((1, 255), (Roue.ANNEAU, 0), (Roue.DISQUE, 255)):
        a = r * (1 - rayon) * F
        d.ellipse((a, a, cote * F - a, cote * F - a), fill=plein)
    sortie = Image.new("RGB", (cote, cote), rvb(fond))
    sortie.paste(image, mask=masque.resize((cote, cote), Image.Resampling.LANCZOS))
    return sortie


class Roue(tkinter.Canvas):
    """Choix d'une couleur : l'anneau règle la teinte, le disque la teinte et la force."""

    ANNEAU, LIMITE, DISQUE = 0.82, 0.79, 0.76  # parts du rayon

    def __init__(self, parent, suivre, choisir, cote=250):
        self._s = echelle(parent)
        self._cote = round(cote * self._s)
        self._suivre, self._choisir, self._anneau = suivre, choisir, False
        super().__init__(parent, highlightthickness=0, bd=0, bg=couleur_de(parent), cursor="hand2",
                         width=self._cote, height=self._cote)
        self._image = ImageTk.PhotoImage(image_roue(self._cote, super().cget("bg")), master=self)
        self.create_image(0, 0, image=self._image, anchor="nw")
        self.teinte, self.force = 0.08, 0.0
        self.bind("<Button-1>", self._appui)
        self.bind("<B1-Motion>", self._glisse)
        self.bind("<ButtonRelease-1>", lambda _: self._choisir())
        self.placer(self.teinte, self.force)

    def _polaire(self, e):
        r = self._cote / 2
        dx, dy = e.x - r, r - e.y
        return math.atan2(dy, dx) / math.tau % 1, math.hypot(dx, dy) / r

    def _appui(self, e):
        self._anneau = self._polaire(e)[1] > self.LIMITE
        self._glisse(e)

    def _glisse(self, e):
        teinte, distance = self._polaire(e)
        if self._anneau:  # une couleur presque blanche ne montrerait pas la teinte choisie
            force = self.force if self.force > 0.12 else 1
        else:
            force = min(1, distance / self.DISQUE)
        self.placer(teinte, force)
        self._suivre()

    def placer(self, teinte, force):
        self.teinte, self.force = teinte, force
        self.delete("repere")
        r, angle = self._cote / 2, teinte * math.tau
        for part, rayon, couleur in (((1 + self.ANNEAU) / 2, 9, hexa(teinte, 1)), (force * self.DISQUE * 0.95, 8, hexa(teinte, force))):
            x, y, c = r + r * part * math.cos(angle), r - r * part * math.sin(angle), rayon * self._s
            self.create_oval(x - c - 1, y - c - 1, x + c + 1, y + c + 1, outline="#202020", width=1, tags="repere")
            self.create_oval(x - c, y - c, x + c, y + c, outline="#ffffff", width=2 * self._s, fill=couleur, tags="repere")


def hexa(teinte, force):
    return "#%02x%02x%02x" % tuple(round(255 * v) for v in colorsys.hsv_to_rgb(teinte, force, 1))


class Tuile(_Toile):
    """Appareil, pièce ou enceinte : sa flèche l'ouvre, son interrupteur l'allume ou l'éteint.

    Sans interrupteur (enceintes), toute la tuile ouvre. Avec glisser(x, y) et lacher(x, y), elle se déplace à la
    souris et un crayon remplace la flèche.
    """

    HAUTEUR = 80

    def __init__(self, parent, theme, icone, nom, detail="", ouvrir=None, basculer=None, glisser=None, lacher=None):
        super().__init__(parent, theme, self.HAUTEUR, 200)
        self.icone, self.nom, self.detail = icone, nom, detail
        self.ouvrir, self.basculer, self.glisser = ouvrir, basculer, glisser
        self._lacher, self._prise = lacher, False
        self.allume, self.choisie = None, False
        self._survol = None
        self.bind("<Motion>", lambda e: self._survoler(self._zone(e.x, e.y)))
        self.bind("<Leave>", lambda _: self._survoler(None))
        self.bind("<ButtonRelease-1>", self._clic)
        if glisser:
            self.bind("<Button-1>", self._saisir)
            self.bind("<B1-Motion>", lambda e: self._prise and glisser(e.x_root, e.y_root))

    def _saisir(self, e):
        self._prise = self._zone(e.x, e.y) == "glisser"
        self.montrer(choisie=self._prise)

    def montrer(self, **valeurs):
        if any(getattr(self, k) != v for k, v in valeurs.items()):
            for k, v in valeurs.items():
                setattr(self, k, v)
            self.peindre()

    def _zone(self, x, y):
        """Ce que fait un clic à cet endroit : "ouvrir", "basculer" ou rien."""
        w = self.winfo_width()
        if not (0 <= x < w and 0 <= y < self.winfo_height()):
            return None
        if self.glisser:
            return "ouvrir" if x >= w - 44 * self.s else "glisser"
        if not self.basculer:
            return "ouvrir" if self.ouvrir else None
        if x >= w - 44 * self.s:
            return "ouvrir" if self.ouvrir else None
        return "basculer" if x >= w - 92 * self.s else None

    def _survoler(self, zone):
        if zone != self._survol:
            self._survol = zone
            self.configure(cursor={"glisser": "fleur", None: ""}.get(zone, "hand2"))
            self.peindre()

    def _clic(self, e):
        if self._prise:
            self._prise = False
            self.montrer(choisie=False)
            return self._lacher(e.x_root, e.y_root)
        zone = self._zone(e.x, e.y)
        if zone == "basculer":
            self.basculer()
        elif zone == "ouvrir":
            self.ouvrir()

    def dessiner(self, w, h):
        t, s = self.theme, self.s
        self.fond(image_tuile(w, h, s, t, self.cget("bg"), bool(self.allume or self.choisie), bool(self._survol or self.choisie)))
        dessiner_icone(self, 38 * s, h / 2, 20 * s, self.icone, t.titre)
        droite = w - 14 * s
        if self.basculer or self.glisser:
            if self.ouvrir:
                x = w - 44 * s
                self.create_line(x, h * 0.24, x, h * 0.76, fill=t.melange(t.titre, 0.4), tags="dessin")
                dessiner_icone(self, w - 23 * s, h / 2, 18 * s, CRAYON if self.glisser else CHEVRON, t.texte if self._survol == "ouvrir" else t.titre)
            droite = w - 50 * s  # réservé même sans flèche : les interrupteurs restent alignés
        if self.basculer:
            lw, lh = round(40 * s), round(22 * s)
            self._inter = ImageTk.PhotoImage(
                image_interrupteur(lw, lh, t, self.allume, t.panneau), master=self)
            self.create_image(droite, h / 2, image=self._inter, anchor="e", tags="dessin")
            droite -= lw + 6 * s
        x = 72 * s
        gras, petit = police(self, 14 * s, True), police(self, 12 * s)
        lignes, mots = [self.nom], self.nom.split()
        if gras.measure(self.nom) > droite - x and len(mots) > 1:  # un long nom passe sur deux lignes
            n = next((n for n in range(len(mots) - 1, 0, -1) if gras.measure(" ".join(mots[:n])) <= droite - x), 1)
            lignes = [" ".join(mots[:n]), " ".join(mots[n:])]
            if max(map(gras.measure, lignes)) > droite - x:
                gras = police(self, 12 * s, True)
        haut = h / 2 - 10 * s * len(lignes)
        for i, ligne in enumerate(lignes):
            self.create_text(x, haut + 19 * s * i, text=raccourcir(ligne, gras, droite - x), anchor="w", font=gras,
                             fill=t.texte, tags="dessin")
        self.create_text(x, haut + 19 * s * len(lignes) + 2 * s, text=raccourcir(self.detail, petit, droite - x), anchor="w", font=petit,
                         fill=t.pale, tags="dessin")


class Tableau(_Toile):
    """Liste compacte en colonnes : un point de couleur et un nom, cliquables."""

    def __init__(self, parent, theme, cliquer, hauteur=300):
        super().__init__(parent, theme, hauteur)
        self.lignes, self._cliquer = [], cliquer  # lignes : (texte, couleur)
        self.configure(cursor="hand2")
        self.bind("<ButtonRelease-1>", self._clic)

    def montrer(self, lignes):
        if lignes != self.lignes:
            self.lignes = lignes
            self.peindre()

    def _grille(self):
        w, h = self._taille
        rangees = max(1, int(h // (26 * self.s)))
        colonnes = max(3, -(-len(self.lignes) // rangees))
        rangees = max(1, -(-len(self.lignes) // colonnes))
        # Chaque colonne prend la largeur de son nom le plus long ; le reste est partagé.
        for taille in (13, 12, 11, 10):
            fonte = police(self, taille * self.s)
            largeurs = [max((fonte.measure(texte) for texte, _ in self.lignes[i * rangees:(i + 1) * rangees]), default=0)
                        + 32 * self.s for i in range(colonnes)]
            if (reste := w - sum(largeurs)) >= 0:
                break
        bords = [0]
        for largeur in largeurs:
            bords.append(bords[-1] + largeur + reste / colonnes)
        return rangees, bords, min(26 * self.s, h / rangees), fonte

    def _clic(self, e):
        rangees, bords, hauteur, _ = self._grille()
        i = (bisect(bords, e.x) - 1) * rangees + int(e.y // hauteur)
        if 0 <= e.y < rangees * hauteur and 0 <= i < len(self.lignes):
            self._cliquer(i)

    def dessiner(self, w, h):
        s, (rangees, bords, hauteur, fonte) = self.s, self._grille()
        for i, (texte, couleur) in enumerate(self.lignes):
            x, fin, y = *bords[i // rangees:i // rangees + 2], (i % rangees + 0.5) * hauteur
            self.create_oval(x + 3 * s, y - 4 * s, x + 11 * s, y + 4 * s, fill=couleur, outline="", tags="dessin")
            self.create_text(x + 20 * s, y, text=raccourcir(texte, fonte, fin - x - 24 * s), anchor="w", font=fonte,
                             fill=self.theme.texte, tags="dessin")


class Choix(_Toile):
    """Sections de cases à cliquer, sur autant de rangées que la place le permet ; ‹ et › montrent la suite.

    Section : titre, cases, et si besoin aide (texte quand elle est vide), colonnes, retour (vrai : ‹ devant le titre).
    Case : icone, nom, detail, etoile (vrai, faux ou None), fleche, et valeur, transmise à agir(action, valeur).
    Actions : "lancer", "etoile", "ouvrir", "retour", et "survol" avec un nom trop long pour sa case, ou None.
    """

    RANGEE, TITRE = 42, 26

    def __init__(self, parent, theme, agir):
        super().__init__(parent, theme, 100)  # le minimum ; elle prend ensuite toute la place libre
        self._agir, self._sections, self._pages, self._zones, self._survol = agir, [], [], [], None
        self._coupes, self._annonce = {}, None  # noms trop longs, et celui qui est montré ailleurs en entier
        self.bind("<Motion>", lambda e: self._survoler(self._zone(e.x, e.y)))
        self.bind("<Leave>", lambda _: self._survoler(None))
        self.bind("<ButtonRelease-1>", self._clic)

    def montrer(self, sections, debut=True):
        """debut=False garde la page affichée, par exemple quand seule une étoile change."""
        if sections != self._sections:
            self._pages = [0] * len(sections) if debut or len(sections) != len(self._pages) else self._pages
            self._sections = sections
            self.peindre()

    def _zone(self, x, y):
        return next((z[4:] for z in reversed(self._zones) if z[0] <= x < z[2] and z[1] <= y < z[3]), None)

    def _survoler(self, zone):
        if zone != self._survol:
            self._survol = zone
            self.configure(cursor="hand2" if zone else "")
            self.peindre()
            nom = self._coupes.get(zone[1:]) if zone and zone[0] != "page" else None
            if nom != self._annonce:
                self._annonce = nom
                self._agir("survol", nom)

    def _clic(self, e):
        action, i, k = self._zone(e.x, e.y) or (None, 0, 0)
        if action == "page":
            self._pages[i] += k
            self.peindre()
        elif action:
            self._agir(action, self._sections[i]["cases"][k]["valeur"] if action != "retour" else None)

    def _rangees(self, w, h):
        """Colonnes et rangées de chaque section : la première ne prend pas plus de la moitié si l'autre en a besoin."""
        s = self.s
        libres = max(len(self._sections), int((h - self.TITRE * s * len(self._sections)) // (self.RANGEE * s)))
        colonnes = [x.get("colonnes") or max(2, int(w // (265 * s))) for x in self._sections]
        besoins = [max(1, -(-len(x["cases"]) // c)) for x, c in zip(self._sections, colonnes)]
        if len(besoins) == 2:
            premiere = min(besoins[0], max(libres // 2, libres - besoins[1]))
            besoins = [premiere, min(besoins[1], libres - premiere)]
        return zip(colonnes, [min(b, libres) for b in besoins])

    def dessiner(self, w, h):
        t, s = self.theme, self.s
        self._zones, self._images, self._coupes, y = [], {}, {}, 0
        gras, petit = police(self, 13 * s, True), police(self, 12 * s)
        for i, (section, (colonnes, rangees)) in enumerate(zip(self._sections, self._rangees(w, h))):
            cases, par_page, milieu = section["cases"], colonnes * rangees, y + self.TITRE * s / 2 - 2 * s
            pages = max(1, -(-len(cases) // par_page))
            page = self._pages[i] = min(self._pages[i], pages - 1)
            x, fin = 2 * s, w - 2 * s
            if pages > 1:
                for texte, pas in ((CHEVRON, 1), (f"{page + 1} / {pages}", 0), (RETOUR, -1)):
                    if not pas:
                        self.create_text(fin - 24 * s, milieu, text=texte, font=petit, fill=t.pale, tags="dessin")
                        fin -= 48 * s
                        continue
                    actif = 0 <= page + pas < pages
                    zone = ("page", i, pas)
                    dessiner_icone(self, fin - 12 * s, milieu, 13 * s, texte, t.melange(t.pale, 0.35) if not actif
                                   else t.texte if self._survol == zone else t.titre)
                    if actif:
                        self._zones.append((fin - 26 * s, y, fin + 2 * s, y + self.TITRE * s, *zone))
                    fin -= 26 * s
            if section.get("retour"):
                zone = ("retour", i, 0)
                dessiner_icone(self, x + 7 * s, milieu, 13 * s, RETOUR, t.texte if self._survol == zone else t.titre)
                self._zones.append((0, y, fin, y + self.TITRE * s, *zone))
                x += 22 * s
            self.create_text(x, milieu, text=raccourcir(section["titre"], gras, fin - x - 8 * s), anchor="w", font=gras,
                             fill=t.titre, tags="dessin")
            y += self.TITRE * s
            if not cases:
                self.create_text(2 * s, y + 4 * s, text=section.get("aide", ""), anchor="nw", font=petit, fill=t.pale,
                                 width=w - 4 * s, tags="dessin")
            largeur = (w - 8 * s * (colonnes - 1)) / colonnes
            for n, case in enumerate(cases[page * par_page:(page + 1) * par_page]):
                self._case(i, page * par_page + n, case, n % colonnes * (largeur + 8 * s),
                           y + n // colonnes * self.RANGEE * s, largeur, (self.RANGEE - 6) * s)
            y += self.RANGEE * s * rangees

    def _case(self, i, k, case, x, y, w, h):
        t, s = self.theme, self.s
        survol = self._survol[0] if self._survol and self._survol[1:] == (i, k) and self._survol[0] != "page" else None
        if survol not in self._images:
            fond = t.melange(t.bordure, 0.55 if survol else 0.3)
            self._images[survol] = ImageTk.PhotoImage(image_bouton(
                round(w), round(h), self.cget("bg"), fond, fond, t.melange(t.titre, 0.7 if survol else 0.3)), master=self)
        self.create_image(x, y, image=self._images[survol], anchor="nw", tags="dessin")
        milieu, droite = y + h / 2, x + w
        self._zones.append((x, y, droite, y + h, "lancer", i, k))
        dessiner_icone(self, x + 22 * s, milieu, 16 * s, LECTURE if survol == "lancer" else case["icone"], t.titre)
        for action, icone, visible in (("ouvrir", CHEVRON, case.get("fleche")),
                                       ("etoile", ETOILE_PLEINE if case.get("etoile") else ETOILE, case.get("etoile") is not None)):
            if visible:
                dessiner_icone(self, droite - 18 * s, milieu, 15 * s, icone, t.texte if survol == action else t.titre
                               if action == "ouvrir" or case["etoile"] else t.pale)
                droite -= 32 * s
                self._zones.append((droite, y, droite + 32 * s, y + h, action, i, k))
        x, place = x + 42 * s, droite - x - 48 * s
        gras, petit = police(self, 13 * s, True), police(self, 12 * s)
        nom = case["nom"]
        if gras.measure(nom) <= place:
            self.create_text(x, milieu - 8 * s, text=nom, anchor="w", font=gras, fill=t.texte, tags="dessin")
            self.create_text(x, milieu + 9 * s, text=raccourcir(case["detail"], petit, place), anchor="w", font=petit,
                             fill=t.pale, tags="dessin")
            return
        # Un nom trop long prend aussi la ligne du détail.
        gras, mots = police(self, 12 * s, True), nom.split()
        n = next((n for n in range(len(mots) - 1, 0, -1) if gras.measure(" ".join(mots[:n])) <= place), 1)
        if max(gras.measure(" ".join(mots[:n])), gras.measure(" ".join(mots[n:]))) > place:
            self._coupes[i, k] = nom
        for dy, ligne in ((-8, " ".join(mots[:n])), (8, " ".join(mots[n:]))):
            self.create_text(x, milieu + dy * s, text=raccourcir(ligne, gras, place), anchor="w", font=gras, fill=t.texte,
                             tags="dessin")


class Medaillon(tkinter.Canvas):
    def __init__(self, parent, theme, icone, cote=58):
        s = echelle(parent)
        n = round(cote * s)
        super().__init__(parent, highlightthickness=0, bd=0, bg=couleur_de(parent), width=n, height=n)
        self._image = ImageTk.PhotoImage(image_medaillon(n, theme, self.cget("bg"), False), master=self)
        self.create_image(0, 0, image=self._image, anchor="nw")
        dessiner_icone(self, n / 2, n / 2, n * 0.38, icone, theme.titre)


class Voyant(tkinter.Canvas):
    def __init__(self, parent, theme):
        self._theme, self._s, self._vu = theme, echelle(parent), None
        super().__init__(parent, highlightthickness=0, bd=0, bg=couleur_de(parent), width=1, height=round(24 * self._s))

    def montrer(self, texte, couleur):
        if (texte, couleur) != self._vu:
            self._vu = texte, couleur
            self.delete("all")
            w = dessiner_voyant(self, 400, 0, self._s, self._theme, texte, couleur, self.cget("bg"))
            self.move("all", w - 400, 0)
            self.configure(width=w)


class Entete(_Toile):
    """Grand titre de l'onglet et état de la connexion."""

    def __init__(self, parent, theme):
        super().__init__(parent, theme, 92, 400)
        self._contenu, self._etat = ("", "", ""), None

    def montrer(self, icone, titre, sous_titre):
        self._contenu = icone, titre, sous_titre
        self.peindre()

    def connexion(self, connecte):
        if connecte != self._etat:
            self._etat = connecte
            self.peindre()

    def dessiner(self, w, h):
        t, s = self.theme, self.s
        icone, titre, sous_titre = self._contenu
        self.fond(image_entete(w, h, t))
        dessiner_icone(self, 46 * s, h / 2, 40 * s, icone, t.titre)
        self.create_text(84 * s, h / 2 - 12 * s, text=titre, anchor="w", font=self.police(30, "bold italic"), fill=t.texte, tags="dessin")
        self.create_text(86 * s, h / 2 + 18 * s, text=sous_titre, anchor="w", font=self.police(13, "italic"), fill=t.pale, tags="dessin")
        dessiner_voyant(self, w - round(18 * s), round(h / 2 - 12 * s), s, t, "Connecté" if self._etat else "Non connecté",
                        vert(t) if self._etat else t.pale, t.melange(t.action, 0.2))


class Barre(_Toile):
    """Menu latéral : logo, onglets et décor."""

    def __init__(self, parent, theme, onglets, choisir):
        super().__init__(parent, theme, 400, 200)
        self._onglets, self._choisir = onglets, choisir  # {nom: icône}
        self._choisi = self._survol = None
        self.bind("<Motion>", lambda e: self._survoler(self._sous(e.y)))
        self.bind("<Leave>", lambda _: self._survoler(None))
        self.bind("<Button-1>", lambda e: (nom := self._sous(e.y)) and self._choisir(nom))

    def _sous(self, y):
        rang = int((y / self.s - 128) // 50)
        return list(self._onglets)[rang] if y / self.s >= 128 and rang < len(self._onglets) else None

    def _survoler(self, nom):
        if nom != self._survol:
            self._survol = nom
            self.configure(cursor="hand2" if nom else "")
            self.peindre()

    def choisir(self, nom):
        self._choisi = nom
        self.peindre()

    def dessiner(self, w, h):
        t, s = self.theme, self.s
        self.fond(image_barre(w, h, round((128 + 50 * len(self._onglets) + 10) * s), t))
        dessiner_icone(self, w / 2, 42 * s, 42 * s, MAISON, t.titre)
        gras = police(self, 23 * s, True)
        debut = (w - gras.measure("OverDomo")) / 2
        self.create_text(debut, 86 * s, text="Over", anchor="w", font=gras, fill=t.texte, tags="dessin")
        self.create_text(debut + gras.measure("Over"), 86 * s, text="Domo", anchor="w", font=gras, fill=t.titre, tags="dessin")
        self._images = []
        for i, (nom, icone) in enumerate(self._onglets.items()):
            y, choisi = (128 + 50 * i) * s, nom == self._choisi
            if choisi or nom == self._survol:
                haut, bas = (0.9, 0.45) if choisi else (0.4, 0.2)
                image = image_bouton(round(w - 20 * s), round(42 * s), t.melange(t.action, 0.1), t.melange(t.action, haut),
                                     t.melange(t.action, bas), t.action)
                self._images.append(ImageTk.PhotoImage(image, master=self))
                self.create_image(10 * s, y, image=self._images[-1], anchor="nw", tags="dessin")
            couleur = "#FFFFFF" if choisi else t.texte
            dessiner_icone(self, 38 * s, y + 21 * s, 19 * s, icone, couleur if choisi else t.titre)
            self.create_text(62 * s, y + 21 * s, text=nom, anchor="w", font=self.police(15, "bold" if choisi else "normal"),
                             fill=couleur, tags="dessin")
