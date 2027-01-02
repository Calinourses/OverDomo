"""Fenêtre principale."""

import queue
import re
import threading
import time
import tkinter
import webbrowser
from pathlib import Path
from tkinter import filedialog

import customtkinter as ctk

from . import VERSION, OverDomoError, annuaires, config, ecoute, systeme
from . import appareils as ap
from . import dessin
from .assistant import SCOPES
from .ordinateur import PC
from .page_playlist import PageListes, PagePlaylist, pluriel
from .playlist import ECHEC, MARGE, SUIVANT, Playlist
from .recherche import Recherche
from .themes import DEFAUT, THEMES
from .youtube import Hote, Introuvable

ICONE = Path(__file__).with_name("icone.ico")
ETATS = {"PLAYING": "Lecture", "PAUSED": "En pause", "BUFFERING": "Chargement"}
POLICE = dessin.POLICE
PAGES = {  # onglet : icône, sous-titre
    "Son": (dessin.SON, "Radios, podcasts et musique, sur tes enceintes ou ton PC"),
    "Playlist": (dessin.LISTE, "Choisis des chanteurs, écoute partout, retrouve tout sur YouTube Music"),
    "Lumière": (dessin.LAMPE, "Lampes de la maison, pièce par pièce"),
    "Autres": (dessin.PRISE, "Climatiseurs, télévisions et prises"),
    "Réglages": (dessin.REGLER, "Apparence, compte et appareils"),
    "Système": (dessin.SYSTEME, "Démarrage, mise à jour et désinstallation")}
ICONES = {ap.LUMIERE: dessin.LAMPE, ap.PRISE: dessin.PRISE, ap.CLIM: dessin.CLIM, ap.TELE: dessin.TELE}
TOUTES = "toutes"
SANS_MAISON = ("Le compte Google connecté n'a pas accès à ta maison. Invite-le dans l'application Google Home, puis accepte "
               "l'invitation avec lui.")
# L'application montre les enceintes du même Wi-Fi à tout le monde : les voir ne prouve pas qu'on fait partie de la maison.
SANS_ENCEINTES = ("Google ne trouve pas ta maison avec {}. Dans l'application Google Home, cette adresse doit voir toute ta maison, "
                  "pas seulement tes enceintes : sinon, invite-la.")
LIMITE = "Google ne répond plus pour l'instant : trop de demandes en peu de temps. Réessaie plus tard."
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
    def __init__(self, assistant, enceintes, pc, maj, collection):
        super().__init__()
        self.assistant, self.enceintes, self.pc, self.maj = assistant, enceintes, pc, maj
        self.collection = collection  # les playlists, et leur copie sur YouTube Music
        self.son = collection.compte  # second compte Google, facultatif : il lance aussi la musique et les radios sur les enceintes
        self.lecture_listes, self._listes_lues = False, 0
        self._resultats = queue.Queue()
        self._effacement, self._ferme = None, threading.Event()
        self._onglet, self._etats, self._lus = "Lumière", {}, set()
        self._touches = {}  # appareil : moment de sa dernière commande ; un état demandé avant ne compte plus
        self._voulus = {}  # appareil : (numéro, allumé) demandé à Google, affiché sans attendre sa réponse
        self._verrous = {}  # appareil : verrou, pour que deux commandes arrivent dans l'ordre
        self._numero = self._tours = 0
        self._demandes = {}  # (réglage, lampes) : numéro du dernier choix, les précédents sont abandonnés
        self._choix = {}  # derniers réglages choisis pour une lampe ou une pièce
        self._sans_anglais = set()  # lampes dont Google ne comprend pas le nom en anglais
        # Contenu de l'onglet : pièce (nom), appareil (dict), ou page à part (tuple : son nom, puis ses paramètres).
        self._vue, self._rangement = None, False  # rangement : les tuiles se déplacent à la souris
        self._feuillet, self._place, self._redessin = 0, (3, 5), None
        self._enceinte = config.charger()["enceinte"]  # enceinte choisie dans l'onglet Son, ou PC
        self._nouveaux = None  # (phrase, comptes) si des appareils sont apparus
        self._minuteurs = {}  # enceinte : heure de l'arrêt automatique
        self._playlists = {}  # enceinte : playlist qui y joue
        self.title("OverDomo")
        self.iconbitmap(str(ICONE))
        self.geometry("1100x800")
        self.minsize(980, 660)
        for page in (pc.youtube, collection.page):
            page.attacher(self, lambda faire: self._resultats.put((None, lambda _: faire(), None, None)))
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

    def _chacun(self, faire, elements):
        """faire(élément) pour tous en même temps, hors du fil graphique ; résultats dans l'ordre."""
        resultats, erreurs = [None] * len(elements), []

        def executer(i, element):
            try:
                if not self._ferme.is_set():
                    resultats[i] = faire(element)
            except Exception as e:  # relancée dans le fil appelant, qui la montrera
                erreurs.append(e)

        fils = [threading.Thread(target=executer, args=x, daemon=True) for x in enumerate(elements)]
        for fil in fils:
            fil.start()
        for fil in fils:
            fil.join()
        if erreurs:
            raise erreurs[0]
        return resultats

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
        self._tours = (self._tours + 1) % 5
        if not self._tours:
            self._actualiser()
        self.after(40, self._boucle)  # court : la fenêtre réagit dès que Google répond

    def destroy(self):
        self._ferme.set()
        self.collection.fermer()
        self.pc.youtube.fermer()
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

    def _entree(self, parent, invite=None):
        t = self.t
        return ctk.CTkEntry(
            parent, height=34, corner_radius=4, border_width=1, font=(POLICE, 13), text_color=t.texte,
            fg_color=t.melange(t.bordure, 0.4), border_color=t.bordure, placeholder_text=invite,
            placeholder_text_color=t.pale)

    def _onglets(self, parent, valeurs, commande, largeur):
        t = self.t
        onglets = ctk.CTkSegmentedButton(
            parent, values=valeurs, command=commande, height=34, width=largeur, corner_radius=4, border_width=1,
            dynamic_resizing=False, fg_color=t.bordure, selected_color=t.melange(t.action, 0.6),
            selected_hover_color=t.melange(t.action, 0.8), unselected_color=t.panneau, unselected_hover_color=t.bordure,
            text_color=t.texte, font=(POLICE, 13))
        return onglets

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
            if not isinstance(enfant, Hote):  # la musique continue pendant un changement de thème
                enfant.destroy()
        self.favoris, self.service = annuaires.actualiser(c["favoris"]), c["service"]
        self._recherches, self.propositions, self._gouts = [], {}, {}  # par catégorie ; goûts : favoris déjà étudiés
        self._appareils = [{"piece": "Mes appareils", "type": ap.LUMIERE, "hors_ligne": False, **a}
                           for a in c["appareils"]]
        self._pieces = {ap.chez_google(a, "piece") for a in self._appareils}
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
        self.message.configure(justify="left", wraplength=720)
        self.message.pack(side="bottom", fill="x", padx=20, pady=6)

        self.avis = self._ligne(droite, padx=12)
        self.c_google = self._cadre(self.avis, t.action)
        self.l_google = self._texte(self.c_google)
        self.l_google.configure(justify="left", wraplength=540)
        self.b_google = self._bouton(self.c_google, "Connecter Google", self._reconnecter, True, width=140)
        self.b_google.pack(side="right", padx=12, pady=10)
        self.l_google.pack(side="left", padx=12, pady=10)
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
        self._rangement = False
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
        if isinstance(vue, tuple):
            getattr(self, f"_page_{vue[0]}")(*vue[1:])
        elif self._onglet == "Son":
            self._montrer_enceintes()
        elif self._onglet == "Playlist":
            PageListes(self.page, self).pack(fill="both", expand=True)
        elif self._onglet == "Réglages":
            self._page_programme()
        elif self._onglet == "Système":
            self._page_systeme()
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
        if self._onglet in ("Lumière", "Autres") and not isinstance(self._vue, (dict, tuple)):
            self._ouvrir(self._vue)

    # --- Onglet Son ---

    def _montrer_enceintes(self):
        if self._page_enceintes is None:
            page = self._page_enceintes = ctk.CTkFrame(self.page, fg_color="transparent")
            self.c_tuiles = self._ligne(page)
            self.l_recherche = self._texte(
                page, "Recherche en cours… Le PC doit être sur le même réseau que l'enceinte.", self.t.pale)
            self.c_panneau = ctk.CTkFrame(page, fg_color="transparent")
            self.c_panneau.pack(fill="both", expand=True, pady=(12, 0))
            self.l_absentes = self._texte(page, couleur=self.t.pale, taille=12)
        self._montrer_recherches()  # les playlists ont pu changer
        self._page_enceintes.pack(fill="both", expand=True)

    def _panneau(self, parent):
        cadre = ctk.CTkFrame(parent, fg_color=self.t.panneau, corner_radius=8, border_width=1,
                             border_color=self.t.melange(self.t.titre, 0.5))
        interieur = ctk.CTkFrame(cadre, fg_color="transparent")
        interieur.pack(fill="both", expand=True, padx=20, pady=16)
        return cadre, interieur

    def _choisir_enceinte(self, ident):
        self._enceinte = ident
        config.enregistrer({**config.charger(), "enceinte": ident})
        self._montrer_choisie(ident)

    def _montrer_choisie(self, ident):
        for i, l in self._lignes.items():
            l["tuile"].montrer(choisie=i == ident)
            self._montrer(l["panneau"], i == ident, fill="both", expand=True)

    def _ajouter_tuile(self, l, ident, icone, nom, detail=""):
        l["tuile"] = dessin.Tuile(self.c_tuiles, self.t, icone, nom, detail, lambda: self._choisir_enceinte(ident))
        self._lignes[ident] = l

    def _ranger_enceintes(self):
        """Tuiles côte à côte : les enceintes, « Toutes » dès qu'il y en a deux, puis le PC."""
        idents = [i for i in self._lignes if i not in (TOUTES, PC)]
        if len(idents) > 1:
            if TOUTES not in self._lignes:
                self._creer_toutes()
            idents.append(TOUTES)
        idents.append(PC)
        colonnes = min(len(idents), 4)
        self.c_tuiles.grid_columnconfigure(tuple(range(colonnes)), weight=1, uniform="enceintes")
        for n, i in enumerate(idents):
            self._lignes[i]["tuile"].grid(row=n // colonnes, column=n % colonnes, sticky="ew", padx=(0, 8), pady=(0, 6))
        self._montrer_choisie(self._enceinte if self._enceinte in self._lignes else idents[0])

    def _creer_toutes(self):
        cadre, p = self._panneau(self.c_panneau)
        ligne = self._ligne(p)
        self._texte(ligne, "Toutes les enceintes", gras=True, taille=16).pack(side="left")
        self._texte(ligne, "Le même choix se lance partout.", self.t.pale).pack(side="left", padx=16)
        arret = self._bouton(ligne, "Tout arrêter", width=110)
        arret.configure(command=lambda: (self._playlists.clear(), self.tache(lambda: self._partout("stop"), arret)))
        arret.pack(side="right")
        recherche = self._chercher(p, lambda media: self._partout("ecouter", media), lambda *_: self._playlists.clear())
        self._ajouter_tuile({"panneau": cadre, "recherche": recherche}, TOUTES, dessin.MAISON, "Toutes", "Même écoute")

    # --- Favoris et propositions, communs à toutes les enceintes ---

    def _chercher(self, parent, lancer, enchainer, enceinte=None, musique=None):
        recherche = Recherche(parent, self, lancer, enchainer, enceinte, musique)
        recherche.pack(side="bottom", fill="both", expand=True, pady=(12, 0))  # sous les commandes, affichées plus tard
        self._recherches.append(recherche)
        return recherche

    def favoris_de(self, categorie):
        return [f for f in self.favoris if annuaires.categorie(f) == categorie]

    def est_favori(self, choix):
        return annuaires.cle(choix) in map(annuaires.cle, self.favoris)

    def basculer_favori(self, choix):
        reste = [f for f in self.favoris if annuaires.cle(f) != annuaires.cle(choix)]
        ajout = len(reste) == len(self.favoris)
        self.favoris = [*reste, choix] if ajout else reste
        config.enregistrer({**config.charger(), "favoris": self.favoris})
        self.dire(f"{choix['nom']} est dans tes favoris." if ajout else f"{choix['nom']} n'est plus dans tes favoris.")
        self.proposer(annuaires.categorie(choix))
        self._montrer_recherches()

    def _montrer_recherches(self):
        for recherche in self._recherches:
            recherche.montrer(debut=False)

    def proposer(self, categorie):
        """Cherche ce qui ressemble aux favoris ; les anciennes propositions restent affichées en attendant."""
        favoris = self.favoris_de(categorie)
        gouts = list(map(annuaires.cle, favoris))
        if self._gouts.get(categorie) == gouts:
            return
        self._gouts[categorie] = gouts

        def chercher():
            try:
                return annuaires.propositions(categorie, favoris)
            except OverDomoError:
                return []

        def recues(propositions):
            if self._gouts.get(categorie) is gouts:
                self.propositions[categorie] = propositions
                self._montrer_recherches()
                if not propositions:  # panne : on réessaiera à la prochaine action, et surtout pas en boucle
                    del self._gouts[categorie]

        self.tache(chercher, fini=recues)

    def choisir_service(self, service):
        self.service = service
        config.enregistrer({**config.charger(), "service": service})

    def _creer_enceinte(self, ident):
        t = self.t
        exterieur, cadre = self._panneau(self.c_panneau)
        haut = self._ligne(cadre)
        voyant = dessin.Voyant(haut, t)
        voyant.pack(side="right", anchor="n", pady=4)
        minuteur = self._menu(haut, list(MINUTEURS), lambda m: self._programmer(ident, MINUTEURS[m]), 100)
        minuteur.pack(side="right", anchor="n", padx=(8, 16))
        reste = self._texte(haut, "Arrêt automatique", t.pale)
        reste.pack(side="right", anchor="n", pady=3)
        textes = ctk.CTkFrame(haut, fg_color="transparent")
        textes.pack(side="left", fill="x", expand=True)
        titre = self._ligne(textes)
        l = {"nom": self._texte(titre, gras=True, taille=16), "infos": self._texte(textes, couleur=t.pale), "voyant": voyant,
             "panneau": exterieur, "minuteur": minuteur, "reste": reste}
        l["nom"].pack(side="left")
        if ident == PC:
            l["sortie"] = self._bouton(titre, "Sortie", lambda: l["recherche"].choisir_sortie())
            l["sortie"].pack(side="left", padx=(16, 0))
        l["infos"].configure(justify="left")
        l["infos"].pack(fill="x")
        # Un long titre passe à la ligne au lieu d'être coupé.
        textes.bind("<Configure>", lambda _: l["infos"].configure(
            wraplength=max(200, textes.winfo_width() / dessin.echelle(textes) - 16)))
        l["commandes"] = bas = ctk.CTkFrame(cadre, fg_color="transparent")

        def commande(bouton, action, valeur=None):
            if action == "stop":
                self._playlists.pop(ident, None)
            elif action in ("suivant", "precedent") and ident in self._playlists:
                return self._avancer(ident, 1 if action == "suivant" else -1, bouton)
            self.tache(lambda: self._piloter(ident, action, valeur), bouton,
                       lambda _: ident == PC and action == "volume" and self._retenir_pc())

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
        l["envoyer"] = self._bouton(bas, "Envoyer vers…", lambda: l["recherche"].choisir_lieu(
            self._autres_lieux(ident), lambda vers: self._envoyer_playlist(ident, vers)), width=116)

        # Lecture en cours : piste, avance, position.
        l["lecture"] = lecture = ctk.CTkFrame(cadre, fg_color="transparent")
        for cle, texte, action in (("precedent", "Précédent", "precedent"), ("suivant", "Suivant", "suivant")):
            b = l[cle] = self._bouton(lecture, texte, width=84)
            b.configure(command=lambda x=action, b=b: commande(b, x))
        for cle, texte, pas in (("reculer", "− 30 s", -30), ("avancer", "+ 30 s", 30)):
            b = l[cle] = self._bouton(lecture, texte, width=64)
            b.configure(command=lambda p=pas, b=b: commande(b, "position", (l["position"] or 0) + p))
        l["barre"] = self._curseur(lecture, lambda v: commande(None, "position", (l["duree"] or 0) * v / 100))
        l["temps"], l["playlist"] = self._texte(lecture, couleur=self.t.pale), self._texte(lecture, couleur=self.t.titre)

        l["recherche"] = self._chercher(
            cadre, lambda media: self._piloter(ident, "ecouter", media),
            lambda fiche: self.jouer_playlist(ident, fiche) if fiche else self._playlists.pop(ident, None),
            **{"musique": self._musique_du_pc} if ident == PC else {"enceinte": lambda: l["nom_exact"]})
        self._ajouter_tuile(l, ident, dessin.PC if ident == PC else dessin.SON, "")

    def _lieux(self):
        return [*self.enceintes.lister(), self.pc.etat()]

    def _autres_lieux(self, ident):
        return [{"id": e["id"], "nom": e["nom"], "icone": dessin.PC if e["id"] == PC else dessin.SON,
                 "detail": (e["titre"] or ETATS[e["etat"]]) if e["etat"] in ETATS else "Inactive"}
                for e in self._lieux() if e["pret"] and e["id"] != ident]

    def _piloter(self, ident, action, valeur=None):
        (self.pc if ident == PC else self.enceintes).commander(ident, action, valeur)

    # --- Mon PC ---

    def _musique_du_pc(self, choix, texte=""):
        """Lance un artiste, un titre ou ce qui est écrit ; à appeler hors du fil graphique."""
        nom = texte if choix["type"] == "libre" else choix["nom"]
        titre, artiste = ("", nom) if choix["type"] == "artiste" else (nom, choix.get("artiste", ""))
        video = self.collection.video(choix) if choix["type"] == "titre" else None
        trouve = self.pc.jouer_musique(titre, artiste, melange=choix["type"] != "titre", video=video or None)
        return f"Lecture : {trouve}" if trouve else ""

    def _connecter_youtube(self, bouton):
        self.dire("J'ouvre YouTube Music…")
        self.tache(self.pc.youtube.connecter, bouton,
                   lambda _: self.dire("Connecte ton compte Premium dans la fenêtre de YouTube Music, puis ferme-la."))

    def choisir_sortie(self, sortie):
        self.dire(f"Je passe le son sur {sortie['nom']}…" if sortie["id"] else "Je suis le choix de Windows…")
        self.tache(lambda: self.pc.choisir_sortie(sortie), fini=lambda _: (
            self._retenir_pc(), self.dire(f"Le son du PC sort sur {sortie['nom']}." if sortie["id"]
                                          else "Le son du PC suit le choix de Windows.")))

    def _retenir_pc(self):
        config.enregistrer({**config.charger(), "pc": self.pc.reglages()})

    def _programmer(self, ident, minutes):
        if minutes:
            self._minuteurs[ident] = time.time() + minutes * 60
            self.dire("Le son s'arrêtera tout seul, tant qu'OverDomo reste ouvert.")
        else:
            self._minuteurs.pop(ident, None)

    def _surveiller_minuteurs(self):
        for ident, fin in list(self._minuteurs.items()):
            if time.time() >= fin:
                del self._minuteurs[ident]
                self._playlists.pop(ident, None)
                self.tache(lambda i=ident: self._piloter(i, "stop"), fini=lambda _: self.dire("Arrêt automatique du son."))

    def _partout(self, action, valeur=None):
        """Même commande sur toutes les enceintes prêtes ; à appeler hors du fil graphique."""
        for e in self.enceintes.lister():
            if e["pret"] and (action == "ecouter" or e["etat"] in ETATS):
                self.enceintes.commander(e["id"], action, valeur)

    # --- Playlist : Google lance un titre à la fois, OverDomo demande le suivant ---

    def lire_playlists(self):
        """Relit la liste des playlists du compte YouTube Music, au plus une fois par minute."""
        if self.lecture_listes or not self.collection.connecte() or time.time() - self._listes_lues < 60:
            return
        self.lecture_listes, self._listes_lues = True, time.time()

        def lire():
            try:
                self.collection.lire_listes()
            finally:
                self.lecture_listes = False

        self.tache(lire)

    def jouer_playlist(self, ident, fiche, rang=0):
        """Joue une playlist sur cette enceinte ou sur le PC, sans arrêter celles qui jouent ailleurs."""
        def jouer(_=None):
            if fiche["titres"]:
                self._enchainer(ident, fiche["titres"], rang, fiche)
            else:
                self.dire("Cette playlist est vide.", erreur=True)

        if fiche["lue"]:
            return jouer()
        self.dire("Je lis ses titres…")
        self.tache(lambda: self.collection.relire(fiche), fini=jouer)

    def _enchainer(self, ident, titres, rang=0, fiche=None):
        """Joue ces titres à la suite sur l'enceinte ; sans titre, arrête seulement de suivre la playlist en cours."""
        self._playlists.pop(ident, None)
        if titres:
            self._playlists[ident] = Playlist(titres, rang, 1 if ident == PC else MARGE, fiche)  # sur le PC, tout le titre s'entend
            self._demander_titre(ident)

    def _nom_playlist(self, playlist):
        return court(self.collection.nom(playlist.fiche), 40) if playlist.fiche else "Playlist"

    def _envoyer_playlist(self, ident, vers):
        """Continue la playlist sur une autre enceinte, au début du titre en cours."""
        playlist = self._playlists.pop(ident, None)
        if not playlist:
            return self.dire("La playlist est déjà arrêtée. Relance-la depuis l'enceinte de ton choix.", erreur=True)

        def arreter():
            try:
                self._piloter(ident, "stop")
            except OverDomoError:
                pass  # enceinte débranchée entre-temps : la playlist continue quand même ailleurs

        def continuer(_):
            self._choisir_enceinte(vers)
            self._enchainer(vers, playlist.titres, playlist.rang, playlist.fiche)

        self.tache(arreter, fini=continuer)

    def _avancer(self, ident, pas, bouton=None):
        playlist = self._playlists[ident]
        if playlist.rang + pas >= len(playlist.titres):
            del self._playlists[ident]
            return self.dire(f"{self._nom_playlist(playlist)} : c'était le dernier titre.")
        playlist.rang = max(0, playlist.rang + pas)
        self._demander_titre(ident, bouton)

    def _demander_titre(self, ident, bouton=None):
        playlist = self._playlists[ident]
        rang, titre = playlist.rang, playlist.titre
        enceinte = next((e for e in self._lieux() if e["id"] == ident), None)
        if not enceinte:
            del self._playlists[ident]
            return self.dire("Enceinte introuvable sur le réseau.", erreur=True)
        playlist.demande(enceinte)
        annonce = f"{self._nom_playlist(playlist)}, {rang + 1} / {len(playlist.titres)} : {titre['nom']} de {titre['artiste']}"
        self.dire(annonce)
        phrase = ecoute.demande_musique(titre["nom"], self.service, enceinte["nom"], titre["artiste"])

        def repondu(reponse):
            if self._playlists.get(ident) is not playlist or playlist.rang != rang:
                return  # arrêtée, ou déjà plus loin
            if reponse is None or ap.refus(reponse):
                self._suite_playlist(ident, playlist.rate())
            elif "station" in reponse.lower():
                self.dire(f"{annonce}. {self.station()}")

        def demander():
            try:
                if ident != PC:
                    return self.demander(phrase)
                self._musique_du_pc(titre)
                return ""
            except Introuvable:
                return None
            except OverDomoError:  # rien ne jouera : le message dit pourquoi
                self._resultats.put((None, lambda _: self._playlists.get(ident) is playlist and self._playlists.pop(ident), None, None))
                raise

        self.tache(demander, bouton, repondu)

    def _suite_playlist(self, ident, suite):
        if suite == SUIVANT:
            return self._avancer(ident, 1)
        del self._playlists[ident]
        self.dire("Playlist arrêtée : ses titres ne se lancent pas." if suite == ECHEC
                  else "Playlist arrêtée : autre chose a été lancé.", erreur=suite == ECHEC)

    def _envoyer_playlists(self):
        """Continue les envois demandés vers YouTube Music, même après un redémarrage ou la limite du jour."""
        fiche = self.collection.a_envoyer()
        if not fiche:
            return

        def fini(complet):
            if complet:
                n = len(self.collection.bilan(fiche)[2])
                self.dire(f"« {self.collection.nom(fiche)} » est à jour sur YouTube Music."
                          + f" {pluriel(n, 'titre')} introuvable{'s' * (n > 1)} là-bas." * bool(n))

        self.tache(lambda: self.collection.envoyer(fiche), fini=fini)

    def _suivre_playlists(self):
        for p in self._playlists.values():
            if p.fiche and p.fiche["titres"] and p.titres is not p.fiche["titres"]:
                p.remplacer(p.fiche["titres"])
        for e in self._lieux() if self._playlists else ():
            if e["id"] in self._playlists and (suite := self._playlists[e["id"]].suivre(e)):
                self._suite_playlist(e["id"], suite)

    # --- Actualisation ---

    def _actualiser(self):
        a_connecter = self._a_connecter()
        self._montrer(self.c_google, bool(a_connecter))
        self.entete.connexion(bool(self.assistant.connecte()))
        self._ecrire(self.l_google, self._avis_musique() if a_connecter is self.son else "L'autorisation Google a expiré. Reconnecte-toi pour piloter tes appareils."
                     if self.assistant.expire else "Connecte Google pour piloter les lumières et objets.")
        self._ecrire(self.b_google, "Autoriser" if a_connecter is self.son else "Connecter Google")
        maj = self.maj.disponible
        self._montrer(self.c_maj, bool(maj))
        self._montrer(self.c_nouveaux, bool(self._nouveaux))
        if self._nouveaux:
            self._ecrire(self.l_nouveaux, self._nouveaux[0])
        if maj and maj.pop("proposer", False):
            self.after(10, self._proposer)  # hors de la boucle, qui continue pendant la question
        if maj and self.b_maj.cget("state") == "normal":
            self._ecrire(self.l_maj, f"La version {maj['version']} est disponible.")
        # Un cadre vide garderait sinon sa dernière hauteur.
        if not a_connecter and not maj and not self._nouveaux:
            self.avis.configure(height=1)
        self._surveiller_minuteurs()
        self._suivre_playlists()
        self._envoyer_playlists()
        if self._page_enceintes and self._onglet == "Son":
            self._actualiser_enceintes()

    def _actualiser_enceintes(self):
        enceintes = self.enceintes.lister()
        vues = {(e["nom"] or "").lower() for e in enceintes}
        absentes = [a["nom"] for a in self._appareils if a["type"] == ap.ENCEINTE and a["nom"].lower() not in vues]
        self._ecrire(self.l_absentes, "Introuvable sur le réseau : " + ", ".join(absentes) if absentes else "")
        self._montrer(self.l_absentes, bool(absentes), before=self.c_tuiles, side="bottom", fill="x")
        self._montrer(self.l_recherche, not enceintes, after=self.c_tuiles, fill="x", pady=(6, 0))
        enceintes = [*enceintes, self.pc.etat()]
        nouvelles = [e["id"] for e in enceintes if e["id"] not in self._lignes]
        for ident in nouvelles:
            self._creer_enceinte(ident)
        if nouvelles:
            self._ranger_enceintes()
        for e in enceintes:
            l = self._lignes[e["id"]]
            etat = ETATS.get(e["etat"])
            infos = (e["titre"] or etat) if etat else "Rien en cours de lecture"
            l["voyant"].montrer((etat or "Inactive").upper(), dessin.vert(self.t) if etat else self.t.pale)
            l["nom_exact"] = e["nom"] or ""
            if e["id"] == PC:
                self._ecrire(l["sortie"], "Sortie : " + court(self.pc.sortie["nom"], 34))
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
            deplacable, playlist = bool(etat) and e["deplacable"], self._playlists.get(e["id"])
            self._montrer(l["envoyer"], bool(playlist), side="left", padx=(8, 0))
            self._montrer(l["lecture"], bool(etat) and (deplacable or e["suivant"] or e["precedent"] or bool(playlist)),
                          fill="x", pady=(6, 0))
            for cle, visible in (("precedent", e["precedent"] or playlist), ("suivant", e["suivant"] or playlist), ("reculer", deplacable),
                                 ("avancer", deplacable), ("barre", deplacable), ("temps", deplacable), ("playlist", playlist)):
                self._montrer(l[cle], visible, side="left", padx=(0, 8))
            if playlist:
                self._ecrire(l["playlist"], f"{court(self._nom_playlist(playlist), 20)} : {playlist.rang + 1} / {len(playlist.titres)}")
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
        if not objets and piece:  # la dernière lampe vient de changer de pièce
            return self._ouvrir(None)
        if not objets:
            self._texte(self.page, "Aucun appareil pour l'instant. Récupère-les depuis Google Home :"
                        ).pack(fill="x", pady=(12, 8))
            self._bouton(self.page, "Récupérer mes appareils", self._fenetre_import, True, width=200).pack(anchor="w")
            return
        colonnes, rangees = self._place
        par_feuillet = colonnes * rangees

        haut = self._ligne(self.page, pady=(0, 10))
        if piece:
            self._bouton(haut, "‹  Retour", lambda: self._ouvrir(None), width=100).pack(side="left")
            self._texte(haut, piece, self.t.titre, True, 18).pack(side="left", padx=16)
        elif not self._rangement:
            lire = self._bouton(haut, "Actualiser", width=100)
            lire.configure(command=lambda: self._lire_etats(onglet, lire))
            lire.pack(side="left")
        if self._rangement:
            self._bouton(haut, "Terminé", self._organiser, True, width=100).pack(side="right")
            aide = self._texte(haut)
            aide.pack(side="left")
        else:
            if onglet == "Lumière" and len(objets) > 1:
                inter = dessin.Interrupteur(haut, self.t, lambda: self._commander(
                    objets, not inter.allume,
                    None if piece else ap.phrase("toutes les lumières", "off" if inter.allume else "on")))
                inter.pack(side="right", padx=(10, 12))
                self._texte(haut, "Toute la pièce" if piece else "Toutes les lampes").pack(side="right")
                if piece:
                    ensemble = {"nom": piece, "piece": piece, "type": ap.LUMIERE, "lampes": objets}
                    self._bouton(haut, "Couleurs de la pièce", lambda: self._ouvrir(ensemble), width=160
                                 ).pack(side="right", padx=(0, 20))
                self._tout = inter, objets
                self._montrer_tout()
            self._bouton(haut, "Organiser", self._organiser, width=100
                         ).pack(side="right" if piece else "left", padx=8)

        groupes = [[a] for a in objets]
        if not piece and len(objets) > par_feuillet:
            pieces = {}
            for a in objets:
                pieces.setdefault(a["piece"], []).append(a)
            groupes = list(pieces.values())
        feuillets = -(-len(groupes) // par_feuillet)
        self._feuillet = min(self._feuillet, feuillets - 1)
        if self._rangement:
            ailleurs = ", ou vers « Suivant »" if feuillets > 1 else ""
            self._ecrire(aide, f"Glisse les tuiles pour les ranger{ailleurs}. Le crayon change le nom ou la pièce.")
        sauts = []
        if feuillets > 1:
            bas = self._ligne(self.page, side="bottom", pady=(6, 0))
            for texte, pas, cote in (("Suivant  ›", 1, "right"), ("‹  Précédent", -1, "left")):
                b = self._bouton(bas, texte, lambda p=pas: self._ouvrir(piece, self._feuillet + p), width=110)
                b.configure(state="normal" if 0 <= self._feuillet + pas < feuillets else "disabled")
                b.pack(side=cote)
                if 0 <= self._feuillet + pas < feuillets:
                    sauts.append((b, pas))
            milieu = self._texte(bas, f"{self._feuillet + 1} / {feuillets}", self.t.pale)
            milieu.configure(anchor="center")
            milieu.pack(fill="x", expand=True)
        grille = self._ligne(self.page)
        grille.grid_columnconfigure(tuple(range(colonnes)), weight=1, uniform="tuiles")
        debut = self._feuillet * par_feuillet
        visibles = groupes[debut:debut + par_feuillet]
        tuiles = []

        def placer():
            for i, (tuile, _) in enumerate(tuiles):
                tuile.grid(row=i // colonnes, column=i % colonnes, sticky="ew", padx=(0, 10), pady=(0, 10))

        def survole(element, x, y):
            return (0 <= x - element.winfo_rootx() < element.winfo_width()
                    and 0 <= y - element.winfo_rooty() < element.winfo_height())

        def glisser(tuile, x, y):
            """La tuile prend la place de celle que la souris survole ; les autres se décalent."""
            for i, (autre, _) in enumerate(tuiles):
                if survole(autre, x, y):
                    if autre is not tuile:
                        tuiles.insert(i, tuiles.pop([u for u, _ in tuiles].index(tuile)))
                        placer()
                        self.page.update_idletasks()
                    return

        def lacher(tuile, x, y):
            groupes[debut:debut + par_feuillet] = [groupe for _, groupe in tuiles]
            saut = next((pas for bouton, pas in sauts if survole(bouton, x, y)), 0)
            if saut:  # première place de la page suivante, ou dernière de la précédente
                groupe = groupes.pop(debut + [u for u, _ in tuiles].index(tuile))
                groupes.insert(debut + par_feuillet if saut > 0 else debut - 1, groupe)
            self._appareils = ap.ranger(self._appareils, [a for groupe in groupes for a in groupe])
            self._enregistrer_appareils()
            if saut:
                self._ouvrir(piece, self._feuillet + saut)

        for groupe in visibles:
            if self._rangement:
                tuile = self._tuile_a_ranger(grille, groupe, glisser, lacher)
            elif len(groupe) == 1:
                tuile = self._tuile_appareil(grille, groupe[0])
            else:
                tuile = self._tuile_piece(grille, groupe)
            tuiles.append((tuile, groupe))
        placer()

    def _organiser(self):
        self._rangement = not self._rangement
        self._ouvrir(self._vue, self._feuillet)

    def _tuile_a_ranger(self, parent, groupe, glisser, lacher):
        a, retour = groupe[0], self._vue
        if len(groupe) > 1:
            nom, detail, vue = a["piece"], f"{len(groupe)} lampes", ("nom_piece", a["piece"], retour)
        else:
            nom, detail, vue = a["nom"], a["piece"], ("modifier", a, retour)
        tuile = dessin.Tuile(parent, self.t, ICONES.get(a["type"], dessin.ROUAGE), nom, detail, lambda: self._ouvrir(vue),
                             glisser=lambda x, y: glisser(tuile, x, y), lacher=lambda x, y: lacher(tuile, x, y))
        return tuile

    # --- Noms et pièces ---

    def _enregistrer_appareils(self):
        config.enregistrer({**config.charger(), "appareils": self._appareils})

    def _formulaire(self, titre, icone, retour):
        """Page avec un bouton de retour et un panneau ; renvoie le panneau et de quoi y ajouter une ligne."""
        self._bouton(self.page, "‹  Retour", lambda: self._ouvrir(retour), width=100).pack(anchor="w", pady=(0, 12))
        cadre, p = self._panneau(self.page)
        cadre.pack(fill="x")
        haut = self._ligne(p, pady=(0, 12))
        dessin.Medaillon(haut, self.t, icone, 60).pack(side="left", padx=(0, 16))
        self._texte(haut, titre, gras=True, taille=20).pack(side="left")

        def ligne(texte):
            rangee = self._ligne(p, pady=8)
            etiquette = self._texte(rangee, texte, self.t.pale, taille=14)
            etiquette.configure(width=110)
            etiquette.pack(side="left")
            return rangee

        return p, ligne

    def _champ(self, parent, valeur, valider):
        champ = self._entree(parent)
        champ.insert(0, valeur)
        champ.bind("<Return>", lambda _: valider())
        champ.pack(side="left", fill="x", expand=True)
        return champ

    def _fin_formulaire(self, p, enregistrer):
        self._texte(p, "Google garde l'ancien nom et l'ancienne pièce tant que tu ne les changes pas aussi dans l'application "
                    "Google Home : il ne laisse pas un programme Windows le faire. D'ici là, tes commandes continuent de "
                    "marcher.", self.t.pale, taille=12).pack(fill="x", pady=(8, 10))
        p.winfo_children()[-1].configure(justify="left", wraplength=700)
        self._bouton(p, "Enregistrer", enregistrer, True, width=130).pack(anchor="e")

    def _page_modifier(self, a, retour):
        p, ligne = self._formulaire(a["nom"], ICONES.get(a["type"], dessin.ROUAGE), retour)
        pieces = list(dict.fromkeys(x["piece"] for x in self._appareils))

        def enregistrer():
            nom, piece = (" ".join(c.get().split()) for c in (self.c_nom, self.c_piece))
            if not nom or not piece:
                return self.dire("Le nom et la pièce ne peuvent pas être vides.", erreur=True)
            if any(x is not a and (x["piece"].lower(), x["nom"].lower()) == (piece.lower(), nom.lower()) for x in self._appareils):
                return self.dire(f"Il y a déjà « {nom} » dans {piece}.", erreur=True)
            ap.changer(a, "nom", nom)
            ap.changer(a, "piece", piece)
            self._enregistrer_appareils()
            self._ouvrir(retour)
            self._annoncer_ecarts()

        self.c_nom = self._champ(ligne("Nom"), a["nom"], enregistrer)
        self.c_piece = self._liste(ligne("Pièce"), pieces)
        self.c_piece.set(a["piece"])
        self.c_piece.pack(side="left", fill="x", expand=True)
        self._bouton(ligne("Toute la pièce"), f"Renommer « {court(a['piece'], 24)} »",
                     lambda: self._ouvrir(("nom_piece", a["piece"], retour)), width=240).pack(side="left")
        self._fin_formulaire(p, enregistrer)

    def _page_nom_piece(self, piece, retour):
        p, ligne = self._formulaire(piece, dessin.MAISON, retour)

        def enregistrer():
            nom = " ".join(self.c_nom.get().split())
            autres = {x["piece"].lower() for x in self._appareils if x["piece"] != piece}
            if not nom:
                return self.dire("Le nom ne peut pas être vide.", erreur=True)
            if nom.lower() in autres:
                return self.dire(f"La pièce « {nom} » existe déjà.", erreur=True)
            for x in self._appareils:
                if x["piece"] == piece:
                    ap.changer(x, "piece", nom)
            self._enregistrer_appareils()
            self._ouvrir(nom if retour == piece else retour)
            self._annoncer_ecarts()

        self.c_nom = self._champ(ligne("Nom"), piece, enregistrer)
        self._fin_formulaire(p, enregistrer)

    def _annoncer_ecarts(self):
        n = len(ap.ecarts(self._appareils))
        self.dire("Enregistré." + (f" À reporter dans Google Home : {n} changement{'s' * (n > 1)} (onglet Réglages)." if n else ""))

    def _page_ecarts(self):
        p, _ = self._formulaire("À reporter dans Google Home", dessin.CRAYON, None)
        ecarts, visibles = ap.ecarts(self._appareils), 8
        for quoi, avant, apres in ecarts[:visibles]:
            rangee = self._ligne(p, pady=2)
            self._texte(rangee, court(quoi, 32), self.t.pale).pack(side="left")
            self._texte(rangee, f"{court(avant, 28)}  →  {court(apres, 28)}", gras=True).pack(side="right")
        if len(ecarts) > visibles:
            self._texte(p, f"… et {len(ecarts) - visibles} autres, montrés ensuite.", self.t.pale).pack(fill="x")
        aide = self._texte(p, "Sur ton téléphone, dans Google Home : touche l'appareil, puis Réglages, Informations sur l'appareil, "
                           "et change le nom ou l'emplacement. Pour une pièce : Réglages de la maison, puis Appareils, groupes et "
                           "pièces. Ensuite, clique ici sur « C'est fait ».", self.t.pale, taille=12)
        aide.configure(justify="left", wraplength=700)
        aide.pack(fill="x", pady=(12, 10))
        fait = self._bouton(p, "C'est fait", principal=True, width=130)
        fait.configure(command=lambda: self._adopter(fait))
        fait.pack(anchor="e")

    def _adopter(self, bouton):
        """Vérifie auprès de Google les nouveaux noms avant d'abandonner les anciens."""
        changes = [a for a in self._appareils if "nom_google" in a or "piece_google" in a]
        renommes = [a for a in changes if "nom_google" in a]

        def verifier():
            def connu(a):
                neuf = {"nom": a["nom"], "type": a["type"]}
                question = ap.phrase(ap.nom_parle(neuf, {x["piece"] for x in self._appareils}), "etat")
                return ap.reconnu(neuf, self._insister(question)) != "inconnu"

            connus = self._chacun(connu, renommes)
            if renommes and not any(connus):
                self._verifier_silence()
            return [a for a, oui in zip(renommes, connus) if not oui]

        def fini(inconnus):
            for a in changes:
                if a not in inconnus:
                    etat = self._etats.pop(self._cle(a), None)
                    ap.adopter(a)
                    if etat:
                        self._etats[self._cle(a)] = etat
            self._pieces = {ap.chez_google(a, "piece") for a in self._appareils}
            self._enregistrer_appareils()
            self._ouvrir(("ecarts",) if inconnus else None)
            if inconnus:
                self.dire("Google ne connaît pas encore : " + ", ".join(a["nom"] for a in inconnus), erreur=True)
            else:
                self.dire("Google et OverDomo sont d'accord.")

        self.tache(verifier, bouton, fini)

    # --- Commande vocale ---

    def _page_vocale(self):
        p, _ = self._formulaire("Commande vocale", dessin.SON, None)
        haut = p.winfo_children()[0]
        self.b_vocal = self._bouton(haut, "Vérifier", principal=True, width=130)
        self.b_vocal.configure(command=self._verifier_vocal)
        self.b_vocal.pack(side="right")
        self.l_vocal = self._texte(p, couleur=self.t.pale)
        self.l_vocal.configure(justify="left", wraplength=760)
        self.l_vocal.pack(fill="x", pady=(0, 8))
        self.tableau = dessin.Tableau(p, self.t, lambda i: self.dire(self._conseil_vocal(self._appareils[i])), 300)
        self.tableau.pack(fill="x")
        self._montrer_vocal()

    def _montrer_vocal(self):
        if self._vue != ("vocale",):
            return
        t = self.t
        couleurs = {"ok": dessin.vert(t), "hors": "#f0a020", "inconnu": "#e5484d", None: t.melange(t.pale, 0.5)}
        avis = [a.get("vocal") for a in self._appareils]
        self.tableau.montrer([(a["nom"], couleurs[v]) for a, v in zip(self._appareils, avis)])
        textes = [f"{avis.count(v)} {mot}" for v, mot in (
            ("ok", "reconnus (vert)"), ("hors", "ne répondent pas (orange)"), ("inconnu", "inconnus de Google (rouge)"),
            (None, "pas encore vérifiés (gris)")) if avis.count(v)]
        self._ecrire(self.l_vocal, " · ".join(textes) + ".\nClique sur un nom pour savoir quoi dire à voix haute, ou quoi faire.")

    def _conseil_vocal(self, a):
        nom, avis = ap.nom_parle(a, self._pieces), a.get("vocal")
        if avis is None:
            return f"{a['nom']} : clique d'abord sur « Vérifier »."
        if avis == "hors":
            return f"Google connaît {nom}, mais l'appareil ne répond pas : vérifie son alimentation et son Wi-Fi."
        if avis == "inconnu":
            return (f"Google ne reconnaît pas « {nom} ». Dis « Ok Google, synchronise mes appareils », puis vérifie à nouveau. "
                    "Sinon, donne-lui un nom plus simple dans Google Home.")
        if sum(ap.chez_google(x, "nom").lower() == ap.chez_google(a, "nom").lower() for x in self._appareils) > 1:
            return f"Plusieurs appareils s'appellent « {nom} » : précise la pièce, par exemple « … {nom} dans {a['piece']} »."
        exemple = {ap.CLIM: f"règle {nom} sur 21 degrés", ap.ENCEINTE: f"joue de la musique sur {nom}"}.get(a["type"], f"allume {nom}")
        return f"Dis : « Ok Google, {exemple} »."

    def _verifier_vocal(self):
        """Demande chaque appareil à Google, doucement : trop de questions d'un coup et il ne répond plus."""
        a_voir = [a for a in self._appareils if not a.get("vocal")] or self._appareils
        reseau = {(e["nom"] or "").lower() for e in self.enceintes.lister()}

        def publier(a, avis):
            self._resultats.put((None, lambda _: self._recevoir_vocal(self._cle(a), avis), None, None))

        def demander(a):
            return self.assistant.dire(ap.phrase(ap.nom_parle(a, self._pieces), "etat"))

        def verifier():
            for a in a_voir:
                if a["type"] == ap.ENCEINTE:  # vue directement sur le réseau
                    publier(a, "ok" if a["nom"].lower() in reseau else "hors")
            liste = [a for a in a_voir if a["type"] != ap.ENCEINTE]
            for i in range(0, len(liste), 3):
                lot = liste[i:i + 3]
                reponses = self._chacun(demander, lot)
                if self._ferme.is_set():
                    return
                if not any(reponses):
                    self._verifier_silence()
                for a, reponse in zip(lot, reponses):
                    reponse = reponse or demander(a)  # un silence isolé mérite une seconde question
                    self._verifier_silence(bool(reponse))
                    publier(a, ap.reconnu(a, reponse))
                self._ferme.wait(1)

        self.dire("Vérification… elle dure environ une minute.")
        self.tache(verifier, self.b_vocal, lambda _: self.dire("Vérification terminée."))

    def _recevoir_vocal(self, cle, avis):
        for a in self._appareils:
            if self._cle(a) == cle:
                a["vocal"] = avis
                if a["type"] != ap.ENCEINTE and avis != "inconnu":
                    a["hors_ligne"] = avis == "hors"
        self._enregistrer_appareils()
        self._montrer_vocal()

    def _tuile_appareil(self, parent, a):
        ouvrir = None if a["type"] in (ap.PRISE, ap.AUTRE) else lambda: self._ouvrir(a)
        tuile = dessin.Tuile(parent, self.t, ICONES.get(a["type"], dessin.ROUAGE), a["nom"], a["piece"], ouvrir,
                             lambda: self._basculer([a]))
        self._objets[self._cle(a)] = tuile
        self._montrer_etat(a)
        return tuile

    def _tuile_piece(self, parent, appareils):
        piece = appareils[0]["piece"]
        tuile = dessin.Tuile(parent, self.t, ICONES.get(appareils[0]["type"], dessin.ROUAGE), piece, "",
                             lambda: self._ouvrir(piece),
                             lambda: self._basculer(appareils))
        self._tuiles_pieces[piece] = tuile, appareils
        self._montrer_piece(piece)
        return tuile

    def _basculer(self, appareils):
        self._commander(appareils, not self._ensemble(appareils))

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
        inter = self.i_appareil = dessin.Interrupteur(haut, t, lambda: self._basculer(groupe or [a]), 36)
        inter.pack(side="right", padx=(12, 4))
        self._bouton(haut, "Modifier", lambda: self._ouvrir(
            ("nom_piece", a["piece"], a["piece"]) if groupe else ("modifier", a, a)), width=100).pack(side="right")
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
            def regler(a):
                with self._verrous.setdefault(self._cle(a), threading.Lock()):
                    if self._demandes[suivi] != numero:
                        return None
                    fait = self._regler_lampe(a, reglage, valeur)
                if fait:
                    self._resultats.put((None, lambda _: self._confirmer([self._cle(a)], True), None, None))
                return fait

            faits = self._chacun(regler, cibles)
            if None in faits:
                return False
            if not all(faits):
                self._verifier_silence(any(faits))
                raise OverDomoError("Google n'a pas pu régler : " + ", ".join(
                    a["nom"] for a, fait in zip(cibles, faits) if not fait))
            return True

        self.tache(executer, None, lambda fait: self.dire("C'est fait.") if fait else None)

    def _regler_lampe(self, a, reglage, valeur):
        """Règle une lampe ; vrai si Google confirme."""
        dit = ap.nom_parle(a, self._pieces)
        if reglage != "couleur":
            reponse = self._insister(ap.phrase(dit, reglage, valeur))
            return bool(reponse) and not ap.refus(reponse)
        if self._cle(a) not in self._sans_anglais:
            nom = ap.teinte_anglaise(*valeur)
            reponse = self._insister(ap.phrase_anglaise(a, self._pieces, nom), "en-US")
            if f"to {nom}" in reponse.lower():  # Google répète la couleur comprise
                return True
        nom = ap.plus_proche(*valeur, ap.TEINTES_FR)
        fait = nom in self._insister(ap.phrase(dit, "couleur", nom)).lower()
        if fait:  # Google comprend ce nom en français seulement
            self._sans_anglais.add(self._cle(a))
        return fait

    # --- Réglages du programme ---

    def _page_programme(self):
        cadre, p = self._panneau(self.page)
        cadre.pack(fill="x")

        def reglage(titre, detail):
            ligne = self._ligne(p, pady=5)
            textes = ctk.CTkFrame(ligne, fg_color="transparent")
            textes.pack(side="left", fill="x", expand=True)
            for l in (self._texte(textes, titre, gras=True, taille=14), self._texte(textes, detail, self.t.pale, taille=12)):
                l.configure(height=20)
                l.pack(fill="x")
            return ligne

        menu = self._menu(reglage("Thème", "Couleurs de la fenêtre"), list(THEMES), self._changer_theme, 220)
        menu.set(next(nom for nom, theme in THEMES.items() if theme == self.t))
        menu.pack(side="right")
        ligne = reglage("Image du menu", "Une image en hauteur, à la place du médaillon")
        self._bouton(ligne, "Choisir", self._choisir_decor, width=106).pack(side="right")
        if (config.DOSSIER / "decor.png").exists():
            self._bouton(ligne, "Retirer", self._retirer_decor, width=106).pack(side="right", padx=(0, 8))
        self._bouton(reglage("Compte de la maison", f"Lumières et objets : {self._compte_google(self.assistant)}"),
                     "Changer de compte" if self.assistant.connecte() else "Se connecter",
                     lambda: self._ouvrir(("compte",)), width=220).pack(side="right")
        choisi = self.son.enregistre()
        self._bouton(reglage("Compte de ta musique", f"Enceintes et playlists : {self._compte_google(self.son)}" if choisi
                             else "Pas encore choisi : tes enceintes utilisent celui de la maison"),
                     "Choisir un compte" if not choisi else "Changer ou retirer" if self.son.permet() else "Autoriser",
                     lambda: self._ouvrir(("youtube",)), width=220).pack(side="right")
        b = self._bouton(reglage("YouTube Music sur le PC", "Ton compte Premium, pour écouter sur Mon PC sans publicité"),
                         "Ouvrir YouTube Music", lambda: self._connecter_youtube(b), width=220)
        b.pack(side="right")
        self._bouton(reglage("Mes appareils", f"{len(self._appareils)} appareils dans la liste"), "Mettre à jour la liste",
                     self._fenetre_import, width=220).pack(side="right")
        self._bouton(reglage("Commande vocale", "Savoir quels appareils Google comprend à la voix"), "Vérifier mes appareils",
                     lambda: self._ouvrir(("vocale",)), width=220).pack(side="right")
        if n := len(ap.ecarts(self._appareils)):
            self._bouton(reglage("Google Home", "Noms et pièces changés dans OverDomo seulement"),
                         f"Voir {'le' if n == 1 else f'les {n}'} changement{'s' * (n > 1)}",
                         lambda: self._ouvrir(("ecarts",)), width=220).pack(side="right")

    # --- Système ---

    def _page_systeme(self):
        installe, pale = systeme.installe(), self.t.pale

        def carte(parent, titre, **pack):
            cadre, p = self._panneau(parent)
            cadre.pack(**pack)
            self._texte(p, titre, self.t.titre, gras=True).pack(fill="x", pady=(0, 6))
            return p

        def bouton(p, texte, commande, detail):
            b = self._bouton(p, texte, commande, width=300, state="normal" if installe else "disabled")
            b.pack(anchor="w", pady=(2, 8))
            l = self._texte(p, detail, pale, taille=12)
            l.configure(justify="left", wraplength=300)
            l.pack(anchor="w")
            return b

        p = carte(self.page, "Démarrage", fill="x", pady=(0, 10))
        ligne = self._ligne(p)
        textes = ctk.CTkFrame(ligne, fg_color="transparent")
        textes.pack(side="left", fill="x", expand=True)
        self._texte(textes, "Démarrer avec Windows", gras=True, taille=14).pack(fill="x")
        self._texte(textes, "Ouvre OverDomo à l'ouverture de ta session." if installe else
                    "Seulement quand OverDomo est installé.", pale, taille=12).pack(fill="x")
        self.i_demarrage = dessin.Interrupteur(ligne, self.t, self._demarrage)
        self.i_demarrage.montrer(systeme.avec_windows())
        self.i_demarrage.pack(side="right")

        bas = self._ligne(self.page)
        bas.columnconfigure((0, 1), weight=1, uniform="cartes")
        gauche, droite = (ctk.CTkFrame(bas, fg_color="transparent") for _ in range(2))
        gauche.grid(row=0, column=0, sticky="nsew", padx=(0, 5))
        droite.grid(row=0, column=1, sticky="nsew", padx=(5, 0))
        self.b_verifier = bouton(
            carte(gauche, "Mise à jour", fill="both", expand=True), "Rechercher une mise à jour", self._verifier,
            f"Version installée : {VERSION}. Vérifiée sur GitHub à chaque démarrage ; une nouvelle version est proposée avant "
            "d'être installée." if installe else
            f"OverDomo {VERSION} est lancé depuis son code source : seule la version installée se met à jour.")
        self.b_desinstaller = bouton(
            carte(droite, "Désinstallation", fill="both", expand=True), "Désinstaller OverDomo…", self._desinstaller,
            "Retire le programme, ses raccourcis et son démarrage avec Windows, après une confirmation. Tes réglages et ta "
            "connexion à Google sont conservés." if installe else "OverDomo n'est pas installé : rien à retirer.")

    def _demarrage(self):
        if not systeme.installe():
            return
        try:
            systeme.demarrer_avec_windows(not self.i_demarrage.allume)
        except OverDomoError as e:
            self.dire(str(e), erreur=True)
        self.i_demarrage.montrer(systeme.avec_windows())

    def _desinstaller(self):
        if not self._question("Désinstaller OverDomo", "Désinstaller OverDomo de ce PC ?\n\nLe programme se ferme, puis se "
                              "retire avec ses raccourcis. Tes réglages et ta connexion à Google sont conservés.", "Désinstaller"):
            return
        try:
            systeme.desinstaller()
        except OverDomoError as e:
            return self.dire(str(e), erreur=True)
        self.destroy()

    def _question(self, titre, texte, oui) -> bool:
        """Question au look du programme, qui attend la réponse ; fermer la fenêtre ou Échap répond non."""
        reponse = []
        f = ctk.CTkToplevel(self, fg_color=self.t.fond)
        f.title(titre)
        f.iconbitmap(str(ICONE))
        f.resizable(False, False)
        f.transient(self)
        l = self._texte(f, texte)
        l.configure(justify="left", wraplength=460)
        l.pack(padx=24, pady=(22, 8), anchor="w")
        ligne = self._ligne(f, padx=20, pady=(8, 20))
        self._bouton(ligne, oui, lambda: (reponse.append(True), f.destroy()), True, width=140).pack(side="right")
        self._bouton(ligne, "Non", f.destroy, width=106).pack(side="right", padx=8)
        f.bind("<Escape>", lambda _: f.destroy())
        f.geometry(f"+{self.winfo_rootx() + 260}+{self.winfo_rooty() + 160}")
        f.after(50, lambda: (f.lift(), f.focus_set()))
        f.wait_visibility()
        f.grab_set()
        self.wait_window(f)
        return bool(reponse)

    def _proposer(self):
        """Nouvelle version trouvée au démarrage : proposée une fois ; le bandeau reste ensuite."""
        maj = self.maj.disponible
        if not maj or self.grab_current():
            return
        nouveautes = f"\n\nNouveautés :\n{maj['notes'][:600]}" if maj.get("notes") else ""
        if self._question("Mise à jour d'OverDomo", f"Une nouvelle version d'OverDomo est disponible : {maj['version']} "
                          f"(installée : {VERSION}).{nouveautes}\n\nMettre à jour maintenant ? Le programme se ferme quelques "
                          "secondes, puis redémarre tout seul.", "Mettre à jour"):
            self._installer()

    def _compte_google(self, google):
        if not google.connecte():
            return "à reconnecter" if google.expire else "pas connecté"
        return (google.compte() or "connecté") + ", à autoriser" * (not google.permet())

    def _a_connecter(self):
        """Le compte Google à connecter, ou None si tout va bien."""
        if not self.assistant.connecte():
            return self.assistant
        return self.son if self.son.expire or self.son.enregistre() and not self.son.permet() else None

    def _avis_musique(self):
        compte = self.son.compte() or "le compte de ta musique"
        return (f"Reconnecte {compte} : Google le demande." if self.son.expire else
                f"Autorise {compte} pour tes enceintes aussi." if not self.son.permet(SCOPES) else
                f"Autorise {compte} pour tes playlists aussi.")

    def _reconnecter(self):
        google = self._a_connecter() or self.assistant
        self._connecter(google.compte(), google=google)  # la page de Google s'ouvre sur la bonne adresse

    def _compte_du_son(self):
        """Celui qui lance la musique et les radios sur les enceintes ; celui de la maison tant qu'aucun autre n'y est autorisé."""
        return self.son if self.son.permet(SCOPES) else self.assistant

    def station(self):
        """Ce qu'il faut savoir quand Google joue une station à la place du titre demandé."""
        google = self._compte_du_son()
        if google is not self.son and self.son.enregistre():
            return ("Google joue une station au lieu du titre, car tes enceintes n'utilisent pas encore "
                    f"{self.son.compte() or 'le compte de ta musique'}. Clique sur « Autoriser », en haut.")
        return ecoute.STATION.format(self.service, google.compte() or "le compte utilisé")

    def _choix_compte(self, p, google):
        """Le compte connecté, et de quoi le retirer ou en connecter un autre."""
        ligne = self._ligne(p, pady=(0, 4))
        self._texte(ligne, "Compte utilisé", self.t.pale).pack(side="left")
        self._texte(ligne, self._compte_google(google), gras=True).pack(side="left", padx=10)

        def retirer():
            google.retirer()
            self.dire("OverDomo a oublié ce compte. Tes playlists y restent, et tes enceintes utilisent celui de la maison.")
            self._ouvrir(self._vue)

        if google is self.son and google.enregistre():
            self._bouton(ligne, "Retirer ce compte", retirer, width=170).pack(side="right")
        if google is self.son and google.connecte() and google.permet():
            return
        ligne = self._ligne(p, pady=4)
        champ = self._entree(ligne, "Ton login : adresse e-mail du compte Google")
        if google is self.son and google.compte():
            champ.insert(0, google.compte())
        connecter = self._bouton(ligne, "Se connecter", principal=True, width=130)
        annuler = self._bouton(ligne, "Annuler", google.annuler, width=106)
        annuler.pack(side="right", padx=(8, 0))
        connecter.pack(side="right", padx=(8, 0))
        champ.pack(side="left", fill="x", expand=True)

        def lancer(_=None):
            adresse = champ.get().strip()
            if adresse and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", adresse):
                return self.dire("Cette adresse e-mail n'est pas complète.", erreur=True)
            if connecter.cget("state") == "normal":
                self._connecter(adresse, connecter, google)

        connecter.configure(command=lancer)
        champ.bind("<Return>", lancer)

    def _page_playlist(self, ident):
        PagePlaylist(self.page, self, ident).pack(fill="both", expand=True)

    def _page_youtube(self, retour=None):
        """Le compte de la musique, pour les enceintes et les playlists ; retour : la page d'où l'on vient."""
        p, _ = self._formulaire("Compte de ta musique", dessin.ENVOI, retour)
        self._choix_compte(p, self.son)
        self._aide(p, "Il lance la musique et les radios sur tes enceintes, et garde tes playlists. Tes lumières et tes objets utilisent "
                      "toujours celui de la maison." + (
                          "" if self.son.connecte() and self.son.permet() else " Ton mot de passe se tape sur la page de Google : "
                          "OverDomo ne le voit jamais. Coche toutes les cases."))
        if self._a_connecter() is self.son:  # déjà préparé : il ne manque qu'un clic, et la place du bandeau
            return
        self._etapes(p, "À faire une seule fois", (
            ("1. Avec le compte de ton projet Google, clique sur « Activer ».", "Activer YouTube",
             f"https://console.cloud.google.com/apis/library/youtube.googleapis.com{config.projet_google()}"),
            ("2. Ajoute le compte de ta musique : Audience, Utilisateurs tests, Ajouter.", "Ouvrir Audience",
             f"https://console.cloud.google.com/auth/audience{config.projet_google()}"),
            ("3. Dans Google Home, il doit voir toute ta maison, pas seulement tes enceintes. Sinon, invite-le.", None, None),
            ("4. Pour choisir un titre exact, il lui faut YouTube Music Premium.", "Voir ses abonnements",
             "https://www.youtube.com/paid_memberships")))

    def _page_compte(self):
        p, _ = self._formulaire("Compte de la maison", dessin.REGLER, None)
        self._choix_compte(p, self.assistant)
        self._aide(p, "Ton mot de passe se tape ensuite sur la page de Google, qui s'ouvre dans ton navigateur. OverDomo ne le voit "
                      "jamais, et ton compte actuel reste connecté tant que le nouveau n'est pas accepté.")
        self._etapes(p, "Pour utiliser un autre compte", (
            ("1. Dans Google Home, invite-le dans ta maison, puis accepte l'invitation avec lui.", None, None),
            ("2. Autorise-le chez Google : Audience, Utilisateurs tests, Ajouter.", "Ouvrir Audience",
             f"https://console.cloud.google.com/auth/audience{config.projet_google()}")))

    def _aide(self, p, texte):
        l = self._texte(p, texte, self.t.pale, taille=12)
        l.configure(justify="left", wraplength=690)
        l.pack(fill="x", pady=(4, 12))

    def _etapes(self, p, titre, etapes):
        self._texte(p, titre, gras=True).pack(fill="x")
        for texte, bouton, adresse in etapes:
            ligne = self._ligne(p, pady=3)
            self._texte(ligne, texte, taille=12).pack(side="left")
            if bouton:
                self._bouton(ligne, bouton, lambda a=adresse: webbrowser.open(a), width=170).pack(side="right")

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
        """Identité d'un appareil : elle ne change pas quand on le renomme ici."""
        return ap.chez_google(a, "piece"), ap.chez_google(a, "nom")

    def _resume(self, a):
        """Allumé ou non, et ce qu'il y a à en dire. Une commande en cours est montrée comme déjà faite."""
        etat = self._etats.get(self._cle(a), {})
        if voulu := self._voulus.get(self._cle(a)):
            return voulu[1], ""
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
        self._rafraichir(etats)

    def _confirmer(self, cles, allume):
        """Google a exécuté la commande."""
        self._touches.update(dict.fromkeys(cles, time.time()))
        self._recevoir_etats({cle: {"allume": allume, "joignable": True} for cle in cles})

    def _rafraichir(self, cles):
        for a in self._appareils:
            if self._cle(a) in cles:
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

        debut = time.time()

        def recevoir(etats):
            self._recevoir_etats({cle: etat for cle, etat in etats.items() if self._touches.get(cle, 0) < debut})

        def publier(etats):
            self._resultats.put((None, recevoir, etats, None))

        def resume(genre):
            """Une seule question pour toutes les lampes, ou toutes les prises ; renvoie les appareils sans réponse."""
            liste = [a for a in restants if a["type"] == genre]
            connus = ap.lire_resume(
                self._insister(ap.RESUMES[genre]), [ap.chez_google(a, "nom") for a in liste]) if liste else {}
            publier({self._cle(a): {"allume": connus[ap.chez_google(a, "nom")], "joignable": True}
                     for a in liste if ap.chez_google(a, "nom") in connus})
            return [a for a in liste if ap.chez_google(a, "nom") not in connus]

        def un(a):
            question = "etat_clim" if a["type"] == ap.CLIM else "etat"
            reponse = self.assistant.dire(ap.phrase(ap.nom_parle(a, self._pieces), question))
            if reponse:
                publier({self._cle(a): ap.lire_etat(reponse)})
            return [] if reponse else [a]

        def lire():
            autres = [a for a in restants if a["type"] not in ap.RESUMES]
            # Les questions générales et les autres appareils partent ensemble.
            lots = self._chacun(lambda x: resume(x) if isinstance(x, str) else un(x), [*ap.RESUMES, *autres])
            muets = [a for lot in lots for a in lot]
            if len(muets) == len(restants):  # rien du tout : inutile d'user la limite du jour à insister
                self._verifier_silence()
            encore = [a for lot in self._chacun(un, muets) for a in lot]
            self._chacun(un, [a for a in encore if a["type"] in ap.RESUMES])  # les autres ont déjà eu deux essais

        self.tache(lire, bouton, lambda _: bouton and self.dire("États à jour."))

    def _insister(self, *demande, google=None):
        """Pour ce qui peut être répété sans risque : Google oublie parfois de répondre à une demande."""
        google = google or self.assistant
        return google.dire(*demande) or google.dire(*demande)

    def _verifier_silence(self, repond=False, google=None):
        """Google se tait sans erreur quand sa limite est atteinte, ou quand le compte n'est pas dans la maison.

        Au-delà de la limite, il ne donne même plus l'heure.
        """
        if not repond and not self._insister(ap.COMPTAGES["total"], google=google):
            raise OverDomoError(LIMITE if not self._insister("quelle heure est-il ?", google=google)
                                else SANS_ENCEINTES.format(google.compte() or "le compte de ta musique") if google is self.son
                                else SANS_MAISON)

    def demander(self, phrase):
        """Lance une écoute sur une enceinte, sans jamais répéter ; explique un silence. À appeler hors du fil graphique."""
        google = self._compte_du_son()
        reponse = google.dire(phrase)
        if not reponse:
            self._verifier_silence(google=google)
        return reponse

    # --- Nouveaux appareils ---

    def _verifier_appareils(self):
        """À chaque démarrage, compare le nombre d'appareils de Google à celui déjà connu."""
        if not self._appareils or not self.assistant.connecte():
            return
        for onglet in ("Lumière", "Autres"):  # lu d'avance : l'onglet s'ouvrira déjà à jour
            if onglet not in self._lus:
                self._lire_etats(onglet)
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
        """Réglage d'un appareil par une phrase."""
        def executer():
            reponse = self.assistant.dire(texte)
            if not reponse:
                self._verifier_silence()
                raise OverDomoError("Google n'a pas confirmé la commande.")
            if ap.refus(reponse):
                raise OverDomoError(reponse)
            return reponse

        def reussi(reponse):
            self.dire(reponse)
            if allume is not None:
                self._confirmer([self._cle(a) for a in appareils], allume)

        self.tache(executer, bouton, reussi)

    def _commander(self, appareils, allumer, phrase=None):
        """Allume ou éteint. L'écran change tout de suite, et revient en arrière si Google refuse.

        Une demande par appareil, toutes en même temps : un nom de pièce peut aussi être celui d'une enceinte.
        """
        cibles = [a for a in appareils if not a["hors_ligne"]] or appareils
        self._numero += 1
        numero, cles = self._numero, [self._cle(a) for a in cibles]
        for cle in cles:
            self._voulus[cle], self._touches[cle] = (numero, allumer), time.time()
            self._verrous.setdefault(cle, threading.Lock())
        self._rafraichir(cles)
        self.dire("Envoi…")
        action = "on" if allumer else "off"

        def remplace(cle):  # un clic plus récent a changé d'avis
            return self._voulus.get(cle, (numero,))[0] != numero

        def finir(cles, fait):
            for cle in cles:
                if not remplace(cle):
                    self._voulus.pop(cle, None)
            if fait:
                self._confirmer(cles, allumer)
            else:
                self._rafraichir(cles)

        def envoyer(cles, texte):
            """Vrai si Google confirme, None si la demande n'est plus d'actualité."""
            fait = False
            tenus = [self._verrous[cle] for cle in sorted(cles)]
            for verrou in tenus:
                verrou.acquire()
            try:
                if all(map(remplace, cles)):
                    return None
                reponse = self._insister(texte)
                fait = bool(reponse) and not ap.refus(reponse)
                return fait
            finally:
                for verrou in tenus:
                    verrou.release()
                self._resultats.put((None, lambda _: finir(cles, fait), None, None))

        def executer():
            if phrase:
                demandes = [(cles, phrase)]
            else:
                demandes = [([self._cle(a)], ap.phrase(ap.nom_parle(a, self._pieces), action)) for a in cibles]
            faits = self._chacun(lambda d: envoyer(*d), demandes)
            if False in faits:
                self._verifier_silence(True in faits)
                noms = "toutes les lampes" if phrase else ", ".join(
                    a["nom"] for a, fait in zip(cibles, faits) if fait is False)
                raise OverDomoError(f"Google n'a pas pu {'allumer' if allumer else 'éteindre'} : {noms}.")
            return None not in faits

        self.tache(executer, None, lambda fait: self.dire("C'est fait.") if fait else None)

    def _connecter(self, adresse="", bouton=None, google=None):
        google = google or self.assistant

        def reussi(_):
            compte = google.compte()
            if google is self.son:
                self._listes_lues = 0
                self.dire(f"Tes enceintes et tes playlists utilisent maintenant {compte or 'ce compte'}.")
                if isinstance(self._vue, tuple) and self._vue[0] == "youtube":
                    self._ouvrir(self._vue[1] if len(self._vue) > 1 else None)
                return None
            self.dire(f"Google est connecté avec {compte}." if compte else "Google est connecté.")
            self._lus.clear()
            self._aller(self._onglet)
            self._verifier_appareils()

        self.dire("Autorise OverDomo dans la page Google qui s'ouvre, en cochant toutes les cases.")
        self.tache(lambda: google.connecter(adresse), bouton or self.b_google, reussi)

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
            appareils = ap.reprendre(self._appareils, appareils)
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
        def fini(version):
            if version:
                self.after(10, self._proposer)
            else:
                self.dire(f"OverDomo est à jour (version {VERSION}).")

        self.tache(self.maj.verifier, self.b_verifier, fini)

    def _installer(self):
        self._ecrire(self.l_maj, "Téléchargement… Windows va te demander ton accord.")
        # L'installateur remplace nos fichiers puis relance OverDomo.
        self.tache(self.maj.installer, self.b_maj, lambda _: self.destroy())
