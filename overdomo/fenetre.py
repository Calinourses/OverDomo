"""Fenêtre principale."""

import queue
import threading
import time
import tkinter
import webbrowser
from pathlib import Path
from tkinter import filedialog

import customtkinter as ctk

from . import VERSION, OverDomoError, config, ecoute
from . import appareils as ap
from . import dessin
from .themes import DEFAUT, THEMES

ICONE = Path(__file__).with_name("icone.ico")
ETATS = {"PLAYING": "Lecture", "PAUSED": "En pause", "BUFFERING": "Chargement"}
POLICE = dessin.POLICE
PAGES = {  # onglet : icône, sous-titre
    "Son": (dessin.SON, "Enceintes, radios, podcasts et musique"),
    "Lumière": (dessin.LAMPE, "Lampes de la maison, pièce par pièce"),
    "Autres": (dessin.PRISE, "Climatiseurs, télévisions et prises"),
    "Réglages": (dessin.REGLER, "Apparence, appareils et mises à jour")}
ICONES = {ap.LUMIERE: dessin.LAMPE, ap.PRISE: dessin.PRISE, ap.CLIM: dessin.CLIM, ap.TELE: dessin.TELE}
TOUTES = "toutes"
MINUTEURS = {"Jamais": 0, "15 min": 15, "30 min": 30, "1 heure": 60, "2 heures": 120}


def duree(secondes) -> str:
    minutes, s = divmod(int(secondes or 0), 60)
    heures, m = divmod(minutes, 60)
    return f"{heures}:{m:02}:{s:02}" if heures else f"{m}:{s:02}"


def court(texte: str, longueur: int = 48) -> str:
    return texte if len(texte) <= longueur else texte[: longueur - 1] + "…"


class Curseur(ctk.CTkSlider):
    """Curseur qui n'envoie sa valeur qu'une fois le geste terminé."""

    def __init__(self, parent, envoyer, mini=0, **options):
        super().__init__(parent, from_=mini, to=100, width=150, command=self._bouge, **options)
        self._envoyer, self._attente, self._a_envoyer = envoyer, None, False
        self.suivre = None  # appelé pendant le geste, sans rien envoyer

    def _bouge(self, _valeur):
        if self.suivre:
            self.suivre()
        if self._attente:
            self.after_cancel(self._attente)
        self._attente, self._a_envoyer = self.after(350, self._finir), True

    def destroy(self):
        if self._a_envoyer:  # page quittée juste après le geste
            self._a_envoyer = False
            self._envoyer(round(self.get()))
        super().destroy()

    def _finir(self):
        self._a_envoyer = False
        self._envoyer(round(self.get()))
        # Laisse à l'enceinte le temps d'annoncer la nouvelle valeur.
        self._attente = self.after(1500, self._liberer)

    def _liberer(self):
        self._attente = None

    def actualiser(self, valeur):
        if self._attente is None:
            self.set(valeur)


class Fenetre(ctk.CTk):
    def __init__(self, assistant, enceintes, maj):
        super().__init__()
        self.assistant, self.enceintes, self.maj = assistant, enceintes, maj
        self._resultats = queue.Queue()
        self._effacement, self._ferme = None, threading.Event()
        self._onglet, self._etats, self._lus = "Lumière", {}, set()
        self._demandes = {}  # (réglage, lampes) : numéro du dernier choix, les précédents sont abandonnés
        self._choix = {}  # derniers réglages choisis pour une lampe ou une pièce
        self._sans_anglais = set()  # lampes dont Google ne comprend pas le nom en anglais
        self._vue = None  # pièce (nom) ou appareil (dict) ouvert dans l'onglet
        self._feuillet, self._place, self._redessin = 0, (3, 5), None
        self._enceinte = None  # enceinte choisie dans l'onglet Son
        self._nouveaux = None  # (phrase, comptes) si des appareils sont apparus
        self._minuteurs = {}  # enceinte : heure de l'arrêt automatique
        self.title("OverDomo")
        self.iconbitmap(str(ICONE))
        self.geometry("1100x800")
        self.minsize(980, 660)
        self._construire()
        self.after(1000, self._verifier_appareils)
        self._boucle()

    # --- Tâches en arrière-plan : la fenêtre ne se fige jamais ---

    def tache(self, travail, bouton=None, fini=None):
        """Exécute travail() hors du fil graphique, puis fini(résultat) dedans."""
        if bouton:
            bouton.configure(state="disabled")

        def executer():
            try:
                resultat, erreur = travail(), None
            except OverDomoError as e:
                resultat, erreur = None, str(e)
            except Exception as e:  # imprévu : on le montre au lieu de l'avaler
                resultat, erreur = None, f"Erreur inattendue : {e}"
            self._resultats.put((bouton, fini, resultat, erreur))

        threading.Thread(target=executer, daemon=True).start()

    def _boucle(self):
        while not self._resultats.empty():
            bouton, fini, resultat, erreur = self._resultats.get()
            if bouton and bouton.winfo_exists():
                bouton.configure(state="normal")
            if erreur:
                self.dire(erreur, erreur=True)
            elif fini:
                fini(resultat)
                if not self._ouverte():
                    return
        self._actualiser()
        self.after(200, self._boucle)

    def destroy(self):
        self._ferme.set()
        super().destroy()

    def _ouverte(self) -> bool:
        try:
            return bool(self.winfo_exists())
        except tkinter.TclError:
            return False

    # --- Éléments aux couleurs du thème ---

    def _bouton(self, parent, texte, commande=None, principal=False, **options):
        return dessin.Bouton(parent, self.t, texte, commande, principal, **options)

    def _texte(self, parent, texte="", couleur=None, gras=False, taille=13):
        return ctk.CTkLabel(parent, text=texte, anchor="w", text_color=couleur or self.t.texte,
                            font=(POLICE, taille, "bold" if gras else "normal"))

    def _menu(self, parent, valeurs, commande=None, largeur=150):
        t = self.t
        return ctk.CTkOptionMenu(
            parent, values=valeurs, command=commande, width=largeur, height=34, corner_radius=4,
            fg_color=t.melange(t.bordure, 0.4), button_color=t.bordure, button_hover_color=t.melange(t.action, 0.45),
            text_color=t.texte, dropdown_fg_color=t.panneau, dropdown_text_color=t.texte,
            dropdown_hover_color=t.melange(t.action, 0.45), font=(POLICE, 13), dropdown_font=(POLICE, 13))

    def _liste(self, parent, valeurs, commande=None, largeur=150):
        """Menu dans lequel on peut aussi écrire."""
        t = self.t
        liste = ctk.CTkComboBox(
            parent, values=valeurs, command=commande, width=largeur, height=34, corner_radius=4, border_width=1,
            fg_color=t.melange(t.bordure, 0.4), border_color=t.bordure, button_color=t.bordure,
            button_hover_color=t.melange(t.action, 0.45), text_color=t.texte, dropdown_fg_color=t.panneau,
            dropdown_text_color=t.texte, dropdown_hover_color=t.melange(t.action, 0.45), font=(POLICE, 13),
            dropdown_font=(POLICE, 13))
        # Un clic sélectionne tout : on écrit directement par-dessus.
        liste.bind("<FocusIn>", lambda e: e.widget.after_idle(e.widget.select_range, 0, "end"))
        return liste

    def _curseur(self, parent, envoyer, mini=0):
        t = self.t
        return Curseur(parent, envoyer, mini, fg_color=t.bordure, progress_color=t.actif,
                       button_color=t.texte, button_hover_color=t.titre)

    def _cadre(self, parent, bordure=None):
        return ctk.CTkFrame(parent, corner_radius=6, border_width=1, fg_color=self.t.fond,
                            border_color=bordure or self.t.bordure)

    def _ligne(self, parent, **pack):
        ligne = ctk.CTkFrame(parent, fg_color="transparent")
        ligne.pack(fill="x", **pack)
        return ligne

    # --- Construction ---

    def _construire(self):
        c = config.charger()
        nom = c["theme"] if c["theme"] in THEMES else DEFAUT
        t = self.t = THEMES[nom]
        ctk.set_appearance_mode("light" if t.clair else "dark")
        self.configure(fg_color=t.fond)
        for enfant in self.winfo_children():
            enfant.destroy()
        self._radios = {nom: {"nom": nom, "url": url} for nom, url in ecoute.RADIOS.items()}
        self._appareils = [{"piece": "Mes appareils", "type": ap.LUMIERE, "hors_ligne": False, **a}
                           for a in c["appareils"]]
        self._pieces = {a["piece"] for a in self._appareils}
        self._lignes, self._objets, self._tuiles_pieces, self._tout, self._effacement = {}, {}, {}, None, None
        self._page_enceintes = None

        lateral = ctk.CTkFrame(self, fg_color=t.melange(t.action, 0.4), corner_radius=0, width=200)
        lateral.pack(side="left", fill="y")
        droite = self.droite = ctk.CTkFrame(self, fg_color=t.fond, corner_radius=0)
        droite.pack(side="left", fill="both", expand=True)

        self.barre = dessin.Barre(lateral, t, {nom_: icone for nom_, (icone, _) in PAGES.items()}, self._aller)
        self.barre.pack(side="top", fill="both", expand=True)

        self.entete = dessin.Entete(droite, t)
        self.entete.pack(fill="x", pady=(0, 8))
        self.message = self._texte(droite)
        self.message.configure(justify="left", wraplength=760)
        self.message.pack(side="bottom", fill="x", padx=20, pady=6)

        self.avis = self._ligne(droite, padx=12)
        self.c_google = self._cadre(self.avis, t.action)
        self.l_google = self._texte(self.c_google)
        self.l_google.pack(side="left", padx=12, pady=10)
        self.b_google = self._bouton(self.c_google, "Connecter Google", self._connecter, True, width=140)
        self.b_google.pack(side="right", padx=12, pady=10)
        self.c_nouveaux = self._cadre(self.avis, t.actif)
        self.l_nouveaux = self._texte(self.c_nouveaux)
        self.l_nouveaux.pack(side="left", padx=12, pady=10)
        self._bouton(self.c_nouveaux, "Mettre à jour la liste", self._fenetre_import, True, width=160
                     ).pack(side="right", padx=12, pady=10)
        self._bouton(self.c_nouveaux, "Ignorer", self._ignorer_nouveaux, width=84).pack(side="right", pady=10)
        self.c_maj = self._cadre(self.avis, t.actif)
        self.l_maj = self._texte(self.c_maj)
        self.l_maj.pack(side="left", padx=12, pady=10)
        self.b_maj = self._bouton(self.c_maj, "Mettre à jour", self._installer, True, width=140)
        self.b_maj.pack(side="right", padx=12, pady=10)

        self.page = ctk.CTkFrame(droite, fg_color=t.fond, corner_radius=0)
        self.page.pack_propagate(False)  # la page s'adapte à la fenêtre, jamais l'inverse
        self.page.pack(fill="both", expand=True, padx=20, pady=(6, 0))
        self.page.bind("<Configure>", self._place_change)
        self._aller(self._onglet)
        self._actualiser()

    def _aller(self, onglet):
        """Affiche un onglet, depuis son début."""
        self._onglet = onglet
        self.barre.choisir(onglet)
        self.entete.montrer(PAGES[onglet][0], onglet, PAGES[onglet][1])
        self._ouvrir(None)
        if onglet in ("Lumière", "Autres") and onglet not in self._lus and self.assistant.connecte():
            self._lire_etats(onglet)

    def _ouvrir(self, vue, feuillet=0):
        """Remplace le contenu de la page : tout tient à l'écran, il n'y a pas d'ascenseur."""
        self._vue, self._feuillet = vue, feuillet
        self._objets, self._tuiles_pieces, self._tout = {}, {}, None
        for enfant in self.page.winfo_children():
            if enfant is self._page_enceintes:
                enfant.pack_forget()  # gardée : elle suit la lecture en cours
            else:
                enfant.destroy()
        if self._onglet == "Son":
            self._montrer_enceintes()
        elif self._onglet == "Réglages":
            self._page_programme()
        elif isinstance(vue, dict):
            self._page_appareil(vue)
        else:
            self._page_tuiles()

    def _place_change(self, e):
        s = dessin.echelle(self.page)
        place = max(2, int(e.width / s // 260)), max(1, int((e.height / s - 100) // (dessin.Tuile.HAUTEUR + 10)))
        if place != self._place:
            self._place = place
            if self._redessin:
                self.after_cancel(self._redessin)
            self._redessin = self.after(120, self._replacer)

    def _replacer(self):
        self._redessin = None
        if self._onglet in ("Lumière", "Autres") and not isinstance(self._vue, dict):
            self._ouvrir(self._vue)

    # --- Onglet Son ---

    def _montrer_enceintes(self):
        if self._page_enceintes is None:
            page = self._page_enceintes = ctk.CTkFrame(self.page, fg_color="transparent")
            self.c_tuiles = self._ligne(page)
            self.l_recherche = self._texte(
                page, "Recherche en cours… Le PC doit être sur le même réseau que l'enceinte.", self.t.pale)
            self.l_recherche.pack(fill="x", pady=12)
            self.c_panneau = self._ligne(page, pady=(12, 0))
            self.l_absentes = self._texte(page, couleur=self.t.pale, taille=12)
            self.l_absentes.pack(side="bottom", fill="x")
        self._page_enceintes.pack(fill="both", expand=True)

    def _panneau(self, parent):
        cadre = ctk.CTkFrame(parent, fg_color=self.t.panneau, corner_radius=8, border_width=1,
                             border_color=self.t.melange(self.t.titre, 0.5))
        interieur = ctk.CTkFrame(cadre, fg_color="transparent")
        interieur.pack(fill="both", expand=True, padx=20, pady=16)
        return cadre, interieur

    def _choisir_enceinte(self, ident):
        self._enceinte = ident
        for i, l in self._lignes.items():
            l["tuile"].montrer(choisie=i == ident)
            self._montrer(l["panneau"], i == ident, fill="x")

    def _ajouter_tuile(self, l, ident, icone, nom, detail=""):
        l["tuile"] = dessin.Tuile(self.c_tuiles, self.t, icone, nom, detail, lambda: self._choisir_enceinte(ident))
        self._lignes[ident] = l

    def _ranger_enceintes(self):
        """Tuiles côte à côte, « Toutes » en dernier dès qu'il y a deux enceintes."""
        idents = [i for i in self._lignes if i != TOUTES]
        if len(idents) > 1:
            if TOUTES not in self._lignes:
                self._creer_toutes()
            idents.append(TOUTES)
        colonnes = min(len(idents), 4)
        self.c_tuiles.grid_columnconfigure(tuple(range(colonnes)), weight=1, uniform="enceintes")
        for n, i in enumerate(idents):
            self._lignes[i]["tuile"].grid(row=n // colonnes, column=n % colonnes, sticky="ew", padx=(0, 8), pady=(0, 6))
        self._choisir_enceinte(self._enceinte if self._enceinte in self._lignes else idents[0])

    def _creer_toutes(self):
        cadre, p = self._panneau(self.c_panneau)
        self._texte(p, "Toutes les enceintes", gras=True, taille=16).pack(fill="x", pady=(0, 12))
        ligne = self._ligne(p)
        arret = self._bouton(ligne, "Tout arrêter", width=110)
        arret.configure(command=lambda: self._partout(arret, "stop"))
        arret.pack(side="right", padx=(8, 0))
        lancer = self._bouton(ligne, "Lancer partout", principal=True, width=120)
        radio = self._menu(ligne, list(self._radios), largeur=200)
        lancer.configure(command=lambda: self._partout(lancer, "ecouter", self._radios[radio.get()]))
        lancer.pack(side="right", padx=(8, 0))
        radio.pack(side="left", fill="x", expand=True)
        self._ajouter_tuile({"panneau": cadre}, TOUTES, dessin.MAISON, "Toutes", "Même radio")

    def _ligne_ecoute(self, cadre, titre):
        ligne = ctk.CTkFrame(cadre, fg_color="transparent")
        if titre == "Radio":
            ligne.pack(fill="x")
        return ligne

    def _lignes_ecoute(self, cadre, l, commande):
        """Radio, podcasts et musique, propres à chaque enceinte."""
        t = self.t
        choix = ctk.CTkSegmentedButton(
            cadre, values=["Radio", "Podcast", "Musique"], height=34, corner_radius=4, border_width=1,
            fg_color=t.bordure, selected_color=t.melange(t.action, 0.6), selected_hover_color=t.melange(t.action, 0.8),
            unselected_color=t.panneau, unselected_hover_color=t.bordure, text_color=t.texte, font=(POLICE, 13))
        choix.set("Radio")
        choix.pack(fill="x", pady=(0, 10))
        ligne = radio = self._ligne_ecoute(cadre, "Radio")
        l["lancer"] = self._bouton(ligne, "Lancer", width=76)
        l["radio"] = self._liste(ligne, [*self._radios, *ecoute.RADIOS_GOOGLE], largeur=190)

        def lancer_radio(_=None):
            nom = l["radio"].get().strip()
            if nom in self._radios:
                commande(l["lancer"], "ecouter", self._radios[nom])
            elif nom:
                self._demander(l, "lancer", ecoute.demande_radio(nom, l["nom_exact"]))

        l["radio"].bind("<Return>", lancer_radio)
        l["lancer"].configure(command=lancer_radio)
        l["lancer"].pack(side="right", padx=(8, 0))
        l["radio"].pack(side="left", fill="x", expand=True)

        ligne = podcast = self._ligne_ecoute(cadre, "Podcast")
        l["episodes"], l["emission"] = {}, None  # émission dont les épisodes sont affichés
        l["podcast"] = self._liste(ligne, list(ecoute.PODCASTS), lambda nom: self._choisir_podcast(l, nom), 210)
        l["podcast"].set("Choisis ou écris")
        l["episode"] = self._menu(ligne, [""])
        l["episode"].configure(state="disabled", dynamic_resizing=False)
        l["episode"].set("Épisodes")
        l["ecouter"] = self._bouton(ligne, "Chercher", width=84)

        def saisie(_=None):
            l["ecouter"].configure(text="Lancer" if l["podcast"].get().strip() == l["emission"] else "Chercher")

        def lancer_podcast(_=None):
            nom = l["podcast"].get().strip()
            if nom == l["emission"]:
                commande(l["ecouter"], "ecouter", l["episodes"][l["episode"].get()])
            elif nom and nom != "Choisis ou écris":
                self._choisir_podcast(l, nom)

        l["podcast"].bind("<KeyRelease>", saisie)
        l["podcast"].bind("<Return>", lancer_podcast)
        l["ecouter"].configure(command=lancer_podcast)
        l["podcast"].pack(side="left")
        l["ecouter"].pack(side="right", padx=(8, 0))
        l["episode"].pack(side="left", fill="x", expand=True, padx=(8, 0))

        musique = self._ligne_ecoute(cadre, "Musique")
        lignes = {"Radio": radio, "Podcast": podcast, "Musique": musique}
        choix.configure(command=lambda nom: [self._montrer(x, n == nom, fill="x") for n, x in lignes.items()])
        self._texte(musique, "Sans Premium : une station dans le style demandé, pas forcément le titre exact.", t.pale,
                    taille=12).pack(side="bottom", fill="x", pady=(4, 0))
        ligne = self._ligne(musique)
        l["musique"] = ctk.CTkEntry(
            ligne, placeholder_text="Titre ou artiste", height=34, corner_radius=4, border_width=1,
            fg_color=t.melange(t.bordure, 0.4), border_color=t.bordure, text_color=t.texte, placeholder_text_color=t.pale,
            font=(POLICE, 13))
        for service in reversed(ecoute.SERVICES):
            l[service] = self._bouton(ligne, service, lambda s=service: self._jouer_musique(l, s), width=116)
            l[service].pack(side="right", padx=(8, 0))
        l["musique"].pack(side="left", fill="x", expand=True)

    def _jouer_musique(self, l, service):
        texte = l["musique"].get().strip()
        if not texte:
            return self.dire("Écris d'abord un titre ou un artiste.", erreur=True)
        self._demander(l, service, ecoute.demande_musique(texte, service, l["nom_exact"]))

    def _demander(self, l, bouton, phrase):
        """Fait lancer une écoute par l'Assistant et affiche sa réponse."""
        def reussi(reponse):
            if reponse:
                return self.dire(reponse, erreur=ap.refus(reponse))
            self.dire("Google n'a pas répondu. Si rien ne démarre, réessaie.", erreur=True)

        self.dire("Je demande à Google…")
        self.tache(lambda: self.assistant.dire(phrase), l[bouton], reussi)

    def _choisir_podcast(self, l, nom):
        """Affiche les épisodes d'une émission du menu, ou cherchée par son nom."""
        l["episodes"], l["emission"] = {}, None
        l["ecouter"].configure(state="disabled", text="Chercher")
        l["episode"].configure(state="disabled")
        l["episode"].set("Chargement…")

        def recus(resultat):
            # Le thème a pu changer, ou une autre émission être choisie entre-temps.
            if not l["podcast"].winfo_exists():
                return
            l["ecouter"].configure(state="normal")
            if l["podcast"].get().strip() != nom:
                return
            if isinstance(resultat, OverDomoError):
                l["episode"].set("Indisponible")
                return self.dire(str(resultat), erreur=True)
            trouve, liste = resultat
            for e in liste:
                base = texte = court(f"{e['jour']}  {e['nom']}".strip(), 80)
                n = 2
                while texte in l["episodes"]:
                    texte, n = f"{base} ({n})", n + 1
                l["episodes"][texte] = e
            l["emission"] = trouve.strip()
            l["podcast"].set(l["emission"])
            l["episode"].configure(values=list(l["episodes"]), state="normal")
            l["episode"].set(next(iter(l["episodes"])))
            l["ecouter"].configure(text="Lancer")

        def lire():
            try:
                trouve, adresse = (nom, ecoute.PODCASTS[nom]) if nom in ecoute.PODCASTS else ecoute.chercher_podcast(nom)
                return trouve, ecoute.episodes(adresse)
            except OverDomoError as e:
                return e

        self.tache(lire, fini=recus)

    def _creer_enceinte(self, ident):
        t = self.t
        exterieur, cadre = self._panneau(self.c_panneau)
        haut = self._ligne(cadre)
        voyant = dessin.Voyant(haut, t)
        voyant.pack(side="right", anchor="n", pady=4)
        textes = ctk.CTkFrame(haut, fg_color="transparent")
        textes.pack(side="left", fill="x", expand=True)
        l = {"nom": self._texte(textes, gras=True, taille=16), "infos": self._texte(textes, couleur=t.pale), "voyant": voyant,
             "panneau": exterieur}
        l["nom"].pack(fill="x")
        l["infos"].configure(justify="left")
        l["infos"].pack(fill="x")
        # Un long titre passe à la ligne au lieu d'être coupé.
        textes.bind("<Configure>", lambda _: l["infos"].configure(
            wraplength=max(200, textes.winfo_width() / dessin.echelle(textes) - 16)))
        l["commandes"] = bas = ctk.CTkFrame(cadre, fg_color="transparent")

        def commande(bouton, action, valeur=None):
            self.tache(lambda: self.enceintes.commander(ident, action, valeur), bouton)

        l["volume"] = self._curseur(bas, lambda v: commande(None, "volume", v))
        self._texte(bas, "Volume", t.pale).pack(side="left", padx=(0, 6))
        l["volume"].pack(side="left")
        l["niveau"] = self._texte(bas, gras=True)
        l["niveau"].configure(width=44)
        l["niveau"].pack(side="left", padx=(6, 0))
        l["muet"] = self._bouton(bas, "Couper le son", width=112)
        l["muet"].configure(command=lambda: commande(l["muet"], "muet", not l["est_muet"]))
        l["pause"] = self._bouton(bas, "Pause", width=84)
        l["pause"].configure(command=lambda: commande(
            l["pause"], "lecture" if l["etat"] == "PAUSED" else "pause"))
        l["stop"] = self._bouton(bas, "Arrêter", width=76)
        l["stop"].configure(command=lambda: commande(l["stop"], "stop"))
        l["muet"].pack(side="left", padx=(8, 0))

        # Lecture en cours : piste, avance, position.
        l["lecture"] = lecture = ctk.CTkFrame(cadre, fg_color="transparent")
        for cle, texte, action in (("precedent", "Précédent", "precedent"), ("suivant", "Suivant", "suivant")):
            b = l[cle] = self._bouton(lecture, texte, width=84)
            b.configure(command=lambda x=action, b=b: commande(b, x))
        for cle, texte, pas in (("reculer", "− 30 s", -30), ("avancer", "+ 30 s", 30)):
            b = l[cle] = self._bouton(lecture, texte, width=64)
            b.configure(command=lambda p=pas, b=b: commande(b, "position", (l["position"] or 0) + p))
        l["barre"] = self._curseur(lecture, lambda v: commande(None, "position", (l["duree"] or 0) * v / 100))
        l["temps"] = self._texte(lecture, couleur=self.t.pale)

        # Réglages rapides.
        reglages = self._ligne(cadre, side="bottom", pady=(14, 0))
        ecoutes = self._ligne(cadre, side="bottom", pady=(16, 0))
        self._lignes_ecoute(ecoutes, l, commande)
        l["minuteur"] = self._menu(reglages, list(MINUTEURS), lambda m: self._programmer(ident, MINUTEURS[m]), 110)
        l["minuteur"].pack(side="right")
        l["reste"] = self._texte(reglages, "Arrêt automatique", self.t.pale)
        l["reste"].pack(side="right", padx=8)
        self._ajouter_tuile(l, ident, dessin.SON, "")

    def _programmer(self, ident, minutes):
        if minutes:
            self._minuteurs[ident] = time.time() + minutes * 60
            self.dire("L'enceinte s'arrêtera toute seule, tant qu'OverDomo reste ouvert.")
        else:
            self._minuteurs.pop(ident, None)

    def _surveiller_minuteurs(self):
        for ident, fin in list(self._minuteurs.items()):
            if time.time() >= fin:
                del self._minuteurs[ident]
                self.tache(lambda i=ident: self.enceintes.commander(i, "stop"),
                           fini=lambda _: self.dire("Arrêt automatique de l'enceinte."))

    def _partout(self, bouton, action, valeur=None):
        """Même commande sur toutes les enceintes prêtes."""
        def executer():
            for e in self.enceintes.lister():
                if e["pret"] and (action == "ecouter" or e["etat"] in ETATS):
                    self.enceintes.commander(e["id"], action, valeur)

        self.tache(executer, bouton)

    # --- Actualisation ---

    def _actualiser(self):
        self._montrer(self.c_google, not self.assistant.connecte())
        self.entete.connexion(bool(self.assistant.connecte()))
        self._ecrire(self.l_google, "L'autorisation Google a expiré. Reconnecte-toi pour piloter tes appareils."
                     if self.assistant.expire else "Connecte Google pour piloter les lumières et objets.")
        maj = self.maj.disponible
        self._montrer(self.c_maj, bool(maj))
        self._montrer(self.c_nouveaux, bool(self._nouveaux))
        if self._nouveaux:
            self._ecrire(self.l_nouveaux, self._nouveaux[0])
        if maj and self.b_maj.cget("state") == "normal":
            self._ecrire(self.l_maj, f"La version {maj['version']} est disponible.")
        # Un cadre vide garderait sinon sa dernière hauteur.
        if self.assistant.connecte() and not maj and not self._nouveaux:
            self.avis.configure(height=1)
        self._surveiller_minuteurs()
        if self._page_enceintes:
            self._actualiser_enceintes()

    def _actualiser_enceintes(self):
        enceintes = self.enceintes.lister()
        vues = {(e["nom"] or "").lower() for e in enceintes}
        absentes = [a["nom"] for a in self._appareils if a["type"] == ap.ENCEINTE and a["nom"].lower() not in vues]
        self._ecrire(self.l_absentes, "Introuvable sur le réseau : " + ", ".join(absentes) if absentes else "")
        nouvelles = [e["id"] for e in enceintes if e["id"] not in self._lignes]
        for ident in nouvelles:
            self.l_recherche.pack_forget()
            self._creer_enceinte(ident)
        if nouvelles:
            self._ranger_enceintes()
        for e in enceintes:
            l = self._lignes[e["id"]]
            etat = ETATS.get(e["etat"])
            infos = (e["titre"] or etat) if etat else "Rien en cours de lecture"
            l["voyant"].montrer((etat or "Inactive").upper(), dessin.vert(self.t) if etat else self.t.pale)
            l["nom_exact"] = e["nom"] or ""
            self._ecrire(l["nom"], court(e["nom"] or "Enceinte", 30))
            self._ecrire(l["infos"], infos if e["pret"] else "Connexion…")
            l["tuile"].montrer(nom=e["nom"] or "Enceinte", allume=bool(etat), detail=(e["titre"] or etat) if etat else "Inactive")
            self._montrer(l["commandes"], e["pret"], fill="x", pady=(6, 0))
            if not e["pret"]:
                continue
            l["volume"].actualiser(e["volume"])
            self._ecrire(l["niveau"], f"{round(l['volume'].get())} %")
            l["est_muet"], l["etat"] = e["muet"], e["etat"]
            self._ecrire(l["muet"], "Rétablir le son" if e["muet"] else "Couper le son")
            self._ecrire(l["pause"], "Reprendre" if e["etat"] == "PAUSED" else "Pause")
            for bouton in (l["pause"], l["stop"]):
                self._montrer(bouton, bool(etat), side="left", padx=(8, 0))
            l["position"], l["duree"] = e["position"], e["duree"]
            deplacable = bool(etat) and e["deplacable"]
            self._montrer(l["lecture"], bool(etat) and (deplacable or e["suivant"] or e["precedent"]),
                          fill="x", pady=(6, 0))
            for cle, visible in (("precedent", e["precedent"]), ("suivant", e["suivant"]), ("reculer", deplacable),
                                 ("avancer", deplacable), ("barre", deplacable), ("temps", deplacable)):
                self._montrer(l[cle], visible, side="left", padx=(0, 8))
            if deplacable:
                l["barre"].actualiser(min(100, 100 * (e["position"] or 0) / e["duree"]))
                self._ecrire(l["temps"], f"{duree(e['position'])} / {duree(e['duree'])}")
            fin = self._minuteurs.get(e["id"])
            self._ecrire(l["reste"], f"Arrêt dans {max(1, round((fin - time.time()) / 60))} min" if fin
                         else "Arrêt automatique")
            if not fin and l["minuteur"].get() != "Jamais":
                l["minuteur"].set("Jamais")

    @staticmethod
    def _ecrire(element, texte):
        if element.cget("text") != texte:
            element.configure(text=texte)

    @staticmethod
    def _montrer(element, visible, **pack):
        if visible and not element.winfo_manager():
            element.pack(**(pack or {"fill": "x", "padx": 8, "pady": (0, 8)}))
        elif not visible and element.winfo_manager():
            element.pack_forget()

    def dire(self, texte, erreur=False):
        self.message.configure(text=texte, text_color=self.t.alerte if erreur else self.t.actif)
        if self._effacement:
            self.after_cancel(self._effacement)
        self._effacement = self.after(9000 if erreur else 5000, lambda: self.message.configure(text=""))

    # --- Onglets Lumière et Autres ---

    def _page_tuiles(self):
        """Pièces ou appareils en tuiles ; plusieurs feuillets si la fenêtre est trop petite."""
        onglet, piece = self._onglet, self._vue
        objets = [a for a in self._appareils if a["type"] in ap.ONGLETS[onglet] and piece in (None, a["piece"])]
        if not objets:
            self._texte(self.page, "Aucun appareil pour l'instant. Récupère-les depuis Google Home :"
                        ).pack(fill="x", pady=(12, 8))
            self._bouton(self.page, "Récupérer mes appareils", self._fenetre_import, True, width=200).pack(anchor="w")
            return
        colonnes, rangees = self._place
        par_feuillet = colonnes * rangees

        haut = self._ligne(self.page, pady=(0, 10))
        if piece:
            self._bouton(haut, "‹  Toutes les pièces", lambda: self._ouvrir(None), width=150).pack(side="left")
            self._texte(haut, piece, self.t.titre, True, 18).pack(side="left", padx=16)
        else:
            lire = self._bouton(haut, "Actualiser", width=100)
            lire.configure(command=lambda: self._lire_etats(onglet, lire))
            lire.pack(side="left")
        if onglet == "Lumière" and len(objets) > 1:
            def tout():
                action = "off" if inter.allume else "on"
                if piece:
                    self._piece(objets, action, inter)
                else:
                    self._google(ap.phrase("toutes les lumières", action), inter, objets, action == "on")

            inter = dessin.Interrupteur(haut, self.t, tout)
            inter.pack(side="right", padx=(10, 12))
            self._texte(haut, "Toute la pièce" if piece else "Toutes les lampes").pack(side="right")
            if piece:
                ensemble = {"nom": piece, "piece": piece, "type": ap.LUMIERE, "lampes": objets}
                self._bouton(haut, "Couleurs de la pièce", lambda: self._ouvrir(ensemble), width=160
                             ).pack(side="right", padx=(0, 20))
            self._tout = inter, objets
            self._montrer_tout()

        groupes = [[a] for a in objets]
        if not piece and len(objets) > par_feuillet:
            pieces = {}
            for a in objets:
                pieces.setdefault(a["piece"], []).append(a)
            groupes = list(pieces.values())
        feuillets = -(-len(groupes) // par_feuillet)
        self._feuillet = min(self._feuillet, feuillets - 1)
        if feuillets > 1:
            bas = self._ligne(self.page, side="bottom", pady=(6, 0))
            for texte, pas, cote in (("Suivant  ›", 1, "right"), ("‹  Précédent", -1, "left")):
                b = self._bouton(bas, texte, lambda p=pas: self._ouvrir(piece, self._feuillet + p), width=110)
                b.configure(state="normal" if 0 <= self._feuillet + pas < feuillets else "disabled")
                b.pack(side=cote)
            milieu = self._texte(bas, f"{self._feuillet + 1} / {feuillets}", self.t.pale)
            milieu.configure(anchor="center")
            milieu.pack(fill="x", expand=True)
        grille = self._ligne(self.page)
        grille.grid_columnconfigure(tuple(range(colonnes)), weight=1, uniform="tuiles")
        debut = self._feuillet * par_feuillet
        for i, groupe in enumerate(groupes[debut:debut + par_feuillet]):
            tuile = self._tuile_appareil(grille, groupe[0]) if len(groupe) == 1 else self._tuile_piece(grille, groupe)
            tuile.grid(row=i // colonnes, column=i % colonnes, sticky="ew", padx=(0, 10), pady=(0, 10))

    def _tuile_appareil(self, parent, a):
        ouvrir = None if a["type"] in (ap.PRISE, ap.AUTRE) else lambda: self._ouvrir(a)
        tuile = dessin.Tuile(parent, self.t, ICONES.get(a["type"], dessin.ROUAGE), a["nom"], a["piece"], ouvrir,
                             lambda: self._basculer(a, tuile))
        self._objets[self._cle(a)] = tuile
        self._montrer_etat(a)
        return tuile

    def _tuile_piece(self, parent, appareils):
        piece = appareils[0]["piece"]
        tuile = dessin.Tuile(parent, self.t, ICONES.get(appareils[0]["type"], dessin.ROUAGE), piece, "",
                             lambda: self._ouvrir(piece),
                             lambda: self._piece(appareils, "off" if tuile.allume else "on", tuile))
        self._tuiles_pieces[piece] = tuile, appareils
        self._montrer_piece(piece)
        return tuile

    def _basculer(self, a, bouton):
        allumer = not self._etats.get(self._cle(a), {}).get("allume")
        self._google(ap.phrase(ap.nom_parle(a, self._pieces), "on" if allumer else "off"), bouton, [a], allumer)

    def _page_appareil(self, a):
        """Réglages d'un appareil, en grand."""
        t, dit = self.t, ap.nom_parle(a, self._pieces)
        onglet, groupe = self._onglet, a.get("lampes")
        # Retour à la pièce si l'on en vient, sinon à l'onglet.
        freres = [x for x in self._appareils if x["type"] in ap.ONGLETS[onglet]]
        voisins = [x for x in freres if x["piece"] == a["piece"]]
        retour = a["piece"] if groupe or len(freres) > self._place[0] * self._place[1] and len(voisins) > 1 else None
        self._bouton(self.page, "‹  Retour", lambda: self._ouvrir(retour), width=100).pack(anchor="w", pady=(0, 12))
        cadre, p = self._panneau(self.page)
        cadre.pack(fill="x")
        haut = self._ligne(p, pady=(0, 18))
        dessin.Medaillon(haut, t, ICONES.get(a["type"], dessin.ROUAGE), 76).pack(side="left", padx=(0, 18))
        inter = self.i_appareil = dessin.Interrupteur(haut, t, lambda: self._piece(
            groupe, "off" if inter.allume else "on", inter) if groupe else self._basculer(a, inter), 36)
        inter.pack(side="right", padx=(12, 4))
        textes = ctk.CTkFrame(haut, fg_color="transparent")
        textes.pack(side="left", fill="x", expand=True)
        self._texte(textes, a["nom"], gras=True, taille=20).pack(fill="x")
        self.l_appareil = self._texte(textes, couleur=t.pale)
        self.l_appareil.pack(fill="x")
        if groupe:
            self._ecrire(self.l_appareil, f"{len(groupe)} lampes")
            self._tout = inter, groupe
            self._montrer_tout()
        else:
            self._montrer_etat(a)

        def envoyer(action, valeur=None, bouton=None, allume=True):
            self._google(ap.phrase(dit, action, valeur), bouton, [a], allume)

        def reglage(titre):
            ligne = self._ligne(p, pady=8)
            etiquette = self._texte(ligne, titre, t.pale, taille=14)
            etiquette.configure(width=110)
            etiquette.pack(side="left")
            return ligne

        if a["type"] == ap.LUMIERE:
            self._reglages_lampes(p, a["nom"], groupe or [a])
        elif a["type"] == ap.CLIM:
            choix = {"valeur": self._etats.get(self._cle(a), {}).get("consigne") or 21.0, "attente": None}
            ligne = reglage("Température")
            affichage = self._texte(ligne, ap.degres(choix["valeur"]) + " °C", gras=True, taille=24)
            affichage.configure(width=110, anchor="center")

            def bouger(pas):
                choix["valeur"] = min(30.0, max(16.0, choix["valeur"] + pas))
                affichage.configure(text=ap.degres(choix["valeur"]) + " °C")
                if choix["attente"]:
                    self.after_cancel(choix["attente"])
                # Sur la fenêtre : l'envoi part même si l'on quitte la page aussitôt.
                choix["attente"] = self.after(900, lambda: envoyer("temperature", choix["valeur"]))

            self._bouton(ligne, "−", lambda: bouger(-0.5), width=44).pack(side="left")
            affichage.pack(side="left", padx=8)
            self._bouton(ligne, "+", lambda: bouger(0.5), width=44).pack(side="left")
            ligne = reglage("Mode")
            for nom, mode in ap.MODES.items():
                b = self._bouton(ligne, nom, width=100)
                b.configure(command=lambda m=mode, b=b: envoyer("mode", m, b))
                b.pack(side="left", padx=(0, 8))
        else:
            for titre, choix in (("Volume", (("Baisser", "volume-"), ("Monter", "volume+"))),
                                 ("Son", (("Couper", "muet"), ("Rétablir", "son")))):
                ligne = reglage(titre)
                for texte, action in choix:
                    b = self._bouton(ligne, texte, width=110)
                    b.configure(command=lambda x=action, b=b: envoyer(x, None, b, None))
                    b.pack(side="left", padx=(0, 8))

    # --- Couleurs ---

    def _reglages_lampes(self, parent, nom, lampes):
        """Roue des couleurs et barres, pour une lampe ou toute une pièce."""
        t = self.t
        cle = nom, len(lampes)
        choix = self._choix.setdefault(cle, {"teinte": 0.08, "force": 0.0, "luminosite": 50, "blanc": 15, "texte": ""})
        ligne = self._ligne(parent)

        def montrer(couleur, texte):
            choix["texte"] = texte
            pastille.configure(fg_color=couleur)
            self._ecrire(l_couleur, texte)

        def nommer():
            anglais = ap.teinte_anglaise(roue.teinte, roue.force)
            return ap.TEINTES[anglais]

        def suivre():
            choix.update(teinte=roue.teinte, force=roue.force)
            c_force.set(round(roue.force * 100))
            if roue.force < 0.12:
                montrer(dessin.hexa(roue.teinte, roue.force), "Blanc")
            else:
                francais, code = nommer()
                montrer(code, francais[0].upper() + francais[1:])

        def envoyer_couleur(_=None):
            if choix["force"] < 0.12:
                return self._regler_lampes(cle, lampes, "blanc", 4000)
            self._regler_lampes(cle, lampes, "couleur", (choix["teinte"], choix["force"]))

        def suivre_force():
            roue.placer(roue.teinte, c_force.get() / 100)
            suivre()

        def kelvins(v):
            mini, maxi = ap.KELVINS
            return round((mini + (maxi - mini) * v / 100) / 100) * 100

        def suivre_blanc():
            choix["blanc"] = c_blanc.get()
            montrer(t.melange(t.titre, 0.2), f"Blanc {kelvins(c_blanc.get())} K")

        def envoyer_luminosite(v):
            choix["luminosite"] = v
            self._regler_lampes(cle, lampes, "luminosite", v)

        roue = self.roue = dessin.Roue(ligne, suivre, envoyer_couleur)
        roue.pack(side="left", padx=(4, 32), pady=(0, 4))
        droite = ctk.CTkFrame(ligne, fg_color="transparent")
        droite.pack(side="left", fill="both", expand=True)
        haut = self._ligne(droite, pady=(0, 10))
        pastille = ctk.CTkFrame(haut, width=34, height=34, corner_radius=17, border_width=1, border_color=t.pale,
                                fg_color=dessin.hexa(choix["teinte"], choix["force"]))
        pastille.pack(side="left", padx=(0, 12))
        l_couleur = self.l_couleur = self._texte(haut, choix["texte"] or "Choisis une couleur", gras=True, taille=16)
        l_couleur.pack(side="left")

        def barre(titre, valeur, envoyer, mini=0):
            self._texte(droite, titre, t.pale).pack(fill="x", pady=(8, 2))
            curseur = self._curseur(droite, envoyer, mini)
            curseur.set(valeur)
            curseur.pack(fill="x")
            return curseur

        c_force = self.c_force = barre("Intensité de la couleur", choix["force"] * 100, envoyer_couleur)
        c_force.suivre = suivre_force
        self.c_luminosite = barre("Luminosité", choix["luminosite"], envoyer_luminosite, 1)
        c_blanc = self.c_blanc = barre("Blanc : de chaud à froid", choix["blanc"],
                                       lambda v: self._regler_lampes(cle, lampes, "blanc", kelvins(v)))
        c_blanc.suivre = suivre_blanc
        roue.placer(choix["teinte"], choix["force"])
        if choix["texte"].startswith("Blanc"):
            pastille.configure(fg_color=t.melange(t.titre, 0.2))
        elif choix["force"] >= 0.12:
            pastille.configure(fg_color=nommer()[1])
        if len(lampes) > 1:
            self._texte(droite, "S'applique aux lampes allumées de la pièce, ou à toutes si elles sont éteintes.", t.pale,
                        taille=12).pack(fill="x", pady=(10, 0))

    def _regler_lampes(self, cle, lampes, reglage, valeur):
        """Une demande par lampe ; un nouveau choix remplace celui qui est en cours."""
        joignables = [a for a in lampes if self._resume(a)[1] != "Hors connexion"] or lampes
        cibles = [a for a in joignables if self._resume(a)[0]] or joignables
        suivi = "luminosite" if reglage == "luminosite" else "couleur", cle
        numero = self._demandes[suivi] = self._demandes.get(suivi, 0) + 1
        self.dire("Envoi…")

        def executer():
            echecs = []
            for a in cibles:
                if self._ferme.is_set() or self._demandes[suivi] != numero:
                    return False
                if self._regler_lampe(a, reglage, valeur):
                    self._resultats.put((None, self._recevoir_etats, {
                        self._cle(a): {"allume": True, "joignable": True}}, None))
                else:
                    echecs.append(a["nom"])
            if echecs:
                raise OverDomoError("Google n'a pas pu régler : " + ", ".join(echecs))
            return True

        self.tache(executer, None, lambda fait: self.dire("C'est fait.") if fait else None)

    def _regler_lampe(self, a, reglage, valeur):
        """Règle une lampe ; vrai si Google confirme."""
        dit = ap.nom_parle(a, self._pieces)
        if reglage != "couleur":
            reponse = self.assistant.dire(ap.phrase(dit, reglage, valeur))
            return bool(reponse) and not ap.refus(reponse)
        if self._cle(a) not in self._sans_anglais:
            nom = ap.teinte_anglaise(*valeur)
            reponse = self.assistant.dire(ap.phrase_anglaise(a, self._pieces, nom), "en-US")
            if f"to {nom}" in reponse.lower():  # Google répète la couleur comprise
                return True
            if not reponse:
                self._sans_anglais.add(self._cle(a))
        nom = ap.plus_proche(*valeur, ap.TEINTES_FR)
        return nom in self.assistant.dire(ap.phrase(dit, "couleur", nom)).lower()

    # --- Réglages du programme ---

    def _page_programme(self):
        cadre, p = self._panneau(self.page)
        cadre.pack(fill="x")

        def reglage(titre, detail):
            ligne = self._ligne(p, pady=10)
            textes = ctk.CTkFrame(ligne, fg_color="transparent")
            textes.pack(side="left", fill="x", expand=True)
            self._texte(textes, titre, gras=True, taille=14).pack(fill="x")
            self._texte(textes, detail, self.t.pale, taille=12).pack(fill="x")
            return ligne

        menu = self._menu(reglage("Thème", "Couleurs de la fenêtre"), list(THEMES), self._changer_theme, 220)
        menu.set(next(nom for nom, theme in THEMES.items() if theme == self.t))
        menu.pack(side="right")
        ligne = reglage("Image du menu", "Une image en hauteur, à la place du réacteur")
        self._bouton(ligne, "Choisir", self._choisir_decor, width=106).pack(side="right")
        if (config.DOSSIER / "decor.png").exists():
            self._bouton(ligne, "Retirer", self._retirer_decor, width=106).pack(side="right", padx=(0, 8))
        self._bouton(reglage("Mes appareils", f"{len(self._appareils)} appareils dans la liste"), "Mettre à jour la liste",
                     self._fenetre_import, width=220).pack(side="right")
        self.b_verifier = self._bouton(reglage("Mises à jour", f"OverDomo {VERSION}"), "Rechercher une mise à jour",
                                       self._verifier, width=220)
        self.b_verifier.pack(side="right")

    def _choisir_decor(self):
        chemin = filedialog.askopenfilename(parent=self, title="Image du menu",
                                            filetypes=[("Images", "*.png *.jpg *.jpeg *.webp *.bmp")])
        if chemin:
            try:
                dessin.enregistrer_decor(chemin)
            except (OSError, ValueError):
                return self.dire("Cette image ne peut pas être lue.", erreur=True)
            self._construire()

    def _retirer_decor(self):
        (config.DOSSIER / "decor.png").unlink(missing_ok=True)
        dessin.image_barre.cache_clear()
        self.after_idle(self._construire)

    # --- États ---

    @staticmethod
    def _cle(a):
        return a["piece"], a["nom"]

    def _resume(self, a):
        """Allumé ou non, et ce qu'il y a à en dire."""
        etat = self._etats.get(self._cle(a), {})
        if etat.get("joignable") is False or (not etat and a["hors_ligne"]):
            return None, "Hors connexion"
        allume = etat.get("allume")
        detail = " · ".join(filter(None, (
            f"Réglé {ap.degres(etat['consigne'])} °C" if etat.get("consigne") and allume else "",
            f"pièce {ap.degres(etat['mesure'])} °C" if etat.get("mesure") else "")))
        return allume, detail[:1].upper() + detail[1:]

    def _montrer_etat(self, a):
        allume, detail = self._resume(a)
        if tuile := self._objets.get(self._cle(a)):
            tuile.montrer(allume=allume, detail=detail or a["piece"])
        if self._vue is a:
            self.i_appareil.montrer(allume)
            etat = {True: "Allumé", False: "Éteint", None: ""}[allume]
            self._ecrire(self.l_appareil, " · ".join(filter(None, (a["piece"], etat, detail))))

    def _ensemble(self, appareils):
        """Allumé dès qu'un appareil l'est ; None si aucun état n'est connu."""
        etats = {self._resume(a)[0] for a in appareils}
        return True if True in etats else False if False in etats else None

    def _montrer_tout(self):
        if self._tout:
            self._tout[0].montrer(self._ensemble(self._tout[1]))

    def _montrer_piece(self, piece):
        tuile, appareils = self._tuiles_pieces[piece]
        allumes = sum(self._resume(a)[0] is True for a in appareils)
        tuile.montrer(allume=self._ensemble(appareils), detail=f"{allumes} sur {len(appareils)} allumée{'s' * (allumes > 1)}" if allumes
                      else f"{len(appareils)} lampes")

    def _recevoir_etats(self, etats):
        for cle, etat in etats.items():
            self._etats[cle] = {**self._etats.get(cle, {}), **etat}
        for a in self._appareils:
            if self._cle(a) in etats:
                self._montrer_etat(a)
        for piece in self._tuiles_pieces:
            self._montrer_piece(piece)
        self._montrer_tout()

    def _lire_etats(self, onglet, bouton=None):
        """Demande les états à Google, avec le moins de questions possible (500 par jour)."""
        self._lus.add(onglet)
        restants = [a for a in self._appareils if a["type"] in ap.ONGLETS[onglet] and not a["hors_ligne"]]
        if not restants:
            return
        if bouton:
            self.dire("Lecture des états…")

        def publier(etats):
            self._resultats.put((None, self._recevoir_etats, etats, None))

        def lire():
            a_lire = restants
            if onglet == "Lumière":
                connus = ap.lire_lumieres(self.assistant.dire("est-ce que la lumière est allumée ?"),
                                          [a["nom"] for a in a_lire])
                publier({self._cle(a): {"allume": connus[a["nom"]], "joignable": True}
                         for a in a_lire if a["nom"] in connus})
                a_lire = [a for a in a_lire if a["nom"] not in connus]
            for a in a_lire:
                if self._ferme.is_set():
                    return
                question = "etat_clim" if a["type"] == ap.CLIM else "etat"
                reponse = self.assistant.dire(ap.phrase(ap.nom_parle(a, self._pieces), question))
                if reponse:
                    publier({self._cle(a): ap.lire_etat(reponse)})

        self.tache(lire, bouton, lambda _: bouton and self.dire("États à jour."))

    # --- Nouveaux appareils ---

    def _verifier_appareils(self):
        """À chaque démarrage, compare le nombre d'appareils de Google à celui déjà connu."""
        if not self._appareils or not self.assistant.connecte():
            return
        anciens = config.charger()["comptes"]

        def compter(*genres):
            comptes = {g: ap.compter(self.assistant.dire(ap.COMPTAGES[g])) for g in genres}
            return {g: n for g, n in comptes.items() if n}

        def chercher():
            try:
                actuels = compter("total")
                if "total" not in actuels or actuels["total"] <= anciens.get("total", 0):
                    return None
                # Premier comptage, ou hausse : on recompte tout pour écarter une réponse passagère.
                complets = compter(*ap.COMPTAGES)
                return complets if complets.get("total") == actuels["total"] else None
            except OverDomoError:
                return None  # hors ligne ou reconnexion à faire : on revérifiera au prochain démarrage

        def fini(comptes):
            if comptes is None:
                return
            if anciens:
                self._nouveaux = ap.nouveautes(anciens, comptes), comptes
            else:
                self._retenir(comptes)

        self.tache(chercher, fini=fini)

    @staticmethod
    def _retenir(comptes):
        config.enregistrer({**config.charger(), "comptes": comptes})

    def _ignorer_nouveaux(self):
        self._retenir(self._nouveaux[1])
        self._nouveaux = None

    # --- Actions ---

    def _google(self, texte, bouton, appareils, allume=None):
        def reussi(reponse):
            if ap.refus(reponse):
                return self.dire(reponse, erreur=True)
            self.dire(reponse or "Commande envoyée.")
            if allume is not None:
                self._recevoir_etats({self._cle(a): {"allume": allume, "joignable": True}
                                      for a in appareils if len(appareils) == 1 or not a["hors_ligne"]})

        self.tache(lambda: self.assistant.dire(texte), bouton, reussi)

    def _piece(self, appareils, action, bouton):
        """Une commande par lampe : un nom de pièce peut aussi être celui d'une enceinte."""
        joignables = [a for a in appareils if not a["hors_ligne"]]

        def executer():
            echecs = []
            for a in joignables:
                if self._ferme.is_set():
                    break
                if ap.refus(self.assistant.dire(ap.phrase(ap.nom_parle(a, self._pieces), action))):
                    echecs.append(a["nom"])
                else:
                    self._resultats.put((None, self._recevoir_etats, {
                        self._cle(a): {"allume": action == "on", "joignable": True}}, None))
            if echecs:
                raise OverDomoError("N'a pas répondu : " + ", ".join(echecs))

        self.tache(executer, bouton, lambda _: self.dire("C'est fait."))

    def _connecter(self):
        def reussi(_):
            self.dire("Google est connecté.")
            self._lus.clear()
            self._aller(self._onglet)
            self._verifier_appareils()

        self.dire("Autorise OverDomo dans la page Google qui s'ouvre.")
        self.tache(self.assistant.connecter, self.b_google, reussi)

    def _fenetre_import(self):
        f = ctk.CTkToplevel(self, fg_color=self.t.fond)
        f.title("Mettre à jour mes appareils")
        f.geometry("560x330")
        f.transient(self)
        f.after(50, f.lift)
        for texte in ("1. Ouvre Google Home et choisis « Appareils ».",
                      "2. Déplie chaque groupe avec sa petite flèche.",
                      "3. Fais Ctrl+S et enregistre la page (type « Page Web complète »).",
                      "4. Choisis ici le fichier enregistré."):
            self._texte(f, texte).pack(fill="x", padx=20, pady=(14, 0))
        ligne = self._ligne(f, side="bottom", padx=20, pady=20)
        self._bouton(ligne, "Choisir le fichier", lambda: self._importer(f), True, width=150).pack(side="right")
        self._bouton(ligne, "Ouvrir Google Home", lambda: webbrowser.open("https://home.google.com/"), width=160
                     ).pack(side="right", padx=8)

    def _importer(self, fenetre):
        chemin = filedialog.askopenfilename(
            parent=fenetre, title="Page Google Home enregistrée", initialdir=Path.home() / "Downloads",
            filetypes=[("Page Web", "*.html *.htm")])
        if not chemin:
            return
        fenetre.destroy()
        try:
            appareils = ap.lire_page(Path(chemin).read_text(encoding="utf-8", errors="replace"))
            config.enregistrer({**config.charger(), "appareils": appareils, "comptes": {}})
        except OSError as e:
            return self.dire(f"Fichier illisible : {e}", erreur=True)
        except OverDomoError as e:
            return self.dire(str(e), erreur=True)
        self._etats.clear()
        self._lus.clear()
        self._nouveaux = None
        self._construire()
        self._verifier_appareils()
        self.dire(f"{len(appareils)} appareils récupérés.")

    def _changer_theme(self, nom):
        config.enregistrer({**config.charger(), "theme": nom})
        if self._effacement:
            self.after_cancel(self._effacement)
        # Après la fin du clic : le menu qui nous appelle va être détruit.
        self.after_idle(self._construire)

    def _verifier(self):
        self.tache(self.maj.verifier, self.b_verifier, lambda version: self.dire(
            f"La version {version} est disponible." if version else "OverDomo est à jour."))

    def _installer(self):
        self._ecrire(self.l_maj, "Téléchargement… Windows va te demander ton accord.")
        # L'installateur remplace nos fichiers puis relance OverDomo.
        self.tache(self.maj.installer, self.b_maj, lambda _: self.destroy())
