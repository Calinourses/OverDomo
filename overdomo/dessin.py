"""Éléments dessinés de la fenêtre : menu latéral, en-tête, cartes, voyants et boutons biseautés."""

import tkinter
from functools import lru_cache
from tkinter import font as polices

import customtkinter as ctk
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageOps, ImageTk

from . import config

POLICE, ICONES = "Segoe UI", "Segoe MDL2 Assets"
SON, LAMPE, ROUAGE, TELE, MARCHE, LIRE, MAISON = "\ue767", "\uea80", "\ue713", "\ue7f4", "\ue7e8", "\ue768", "\ue80f"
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
        if isinstance(parent, Carte):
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


@lru_cache(256)
def _coins(taille):
    """Clair dans deux coins opposés, sombre entre les deux."""
    n = 48
    m = Image.new("L", (n, n))
    m.putdata([int(255 * abs((x + y) / (n - 1) - 1) ** 1.4) for y in range(n) for x in range(n)])
    return m.resize(taille)


@lru_cache(512)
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


@lru_cache(256)
def image_carte(w, h, s, theme, fond, vif):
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
    sombre = Image.new("RGB", taille, rvb(theme.melange(theme.titre, 0.3)))
    image.paste(Image.composite(or_, sombre, _coins(taille)), (0, 0), bord)
    _medaillon(image, int(48 * s) * k, h * k // 2, int(27 * s) * k, theme, vif)
    x = int(88 * s) * k
    ImageDraw.Draw(image).line((x, h * k // 5, x, h * k * 4 // 5), fill=rvb(theme.melange(theme.titre, 0.35)), width=k)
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
    police = polices.Font(root=toile, family=POLICE, size=-round(11 * s), weight="bold")
    h = round(24 * s)
    w = police.measure(texte) + round(34 * s)
    x = droite - w
    image = Image.new("RGB", (w * F, h * F), rvb(fond))
    ImageDraw.Draw(image).rounded_rectangle((F, F, (w - 1) * F, (h - 1) * F), h * F // 2, fill=rvb(theme.fond),
                                            outline=rvb(couleur), width=F)
    r = 4 * s * F
    cx, cy = 14 * s * F, h * F / 2
    ImageDraw.Draw(image).ellipse((cx - r, cy - r, cx + r, cy + r), fill=rvb(couleur))
    toile.image_voyant = ImageTk.PhotoImage(image.resize((w, h), Image.Resampling.LANCZOS), master=toile)
    toile.create_image(x, y, image=toile.image_voyant, anchor="nw", tags="dessin")
    toile.create_text(x + round(23 * s), y + h // 2, text=texte, anchor="w", font=police,
                      fill=couleur if couleur != theme.pale else theme.pale, tags="dessin")
    return w


def raccourcir(texte, police, largeur):
    if police.measure(texte) <= largeur:
        return texte
    while texte and police.measure(texte + "…") > largeur:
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
        self._police = polices.Font(root=self, family=POLICE, size=-round(13 * self._s), weight="bold" if principal else "normal")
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


class Carte(_Toile):
    """Carte d'un appareil : icône, nom, détail, voyant ON/OFF et boutons."""

    HAUTEUR = 108

    def __init__(self, parent, theme, icone, nom, piece):
        super().__init__(parent, theme, self.HAUTEUR, 330)
        self.icone, self.nom, self.piece = icone, nom, piece
        self.allume, self.detail = None, ""
        self._boutons = []

    def boutons(self, *boutons):
        """Boutons affichés, de droite à gauche."""
        self._boutons = boutons
        self.peindre()

    def montrer(self, allume, detail):
        if (allume, detail) != (self.allume, self.detail):
            self.allume, self.detail = allume, detail
            self.peindre()

    def dessiner(self, w, h):
        t, s = self.theme, self.s
        self.fond(image_carte(w, h, s, t, self.cget("bg"), bool(self.allume)))
        dessiner_icone(self, 48 * s, h / 2, 25 * s, self.icone, t.titre)
        place = w - 16 * s
        if self.allume is not None:
            place -= dessiner_voyant(self, w - round(14 * s), round(13 * s), s, t, "ON" if self.allume else "OFF",
                                     vert(t) if self.allume else t.pale, t.panneau)
        gras = polices.Font(root=self, family=POLICE, size=-round(14 * s), weight="bold")
        self.create_text(100 * s, 25 * s, text=raccourcir(self.nom, gras, place - 106 * s), anchor="w", font=gras,
                         fill=t.texte, tags="dessin")
        petit = polices.Font(root=self, family=POLICE, size=-round(12 * s))
        self.create_text(100 * s, 45 * s, text=raccourcir(self.detail or self.piece, petit, w - 116 * s), anchor="w",
                         font=petit, fill=t.pale, tags="dessin")
        x = w - 14 * s
        for b in self._boutons:
            self.create_window(x, h - 12 * s, window=b, anchor="se", tags="dessin")
            x -= b.winfo_reqwidth() + 8 * s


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
        gras = polices.Font(root=self, family=POLICE, size=-round(23 * s), weight="bold")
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
