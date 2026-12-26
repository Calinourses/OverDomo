"""Fenêtre principale."""

import queue
import threading
import tkinter
from pathlib import Path

import customtkinter as ctk

from . import VERSION, OverDomoError, config
from .assistant import phrase
from .themes import DEFAUT, THEMES

ICONE = Path(__file__).with_name("icone.ico")
ETATS = {"PLAYING": "Lecture", "PAUSED": "En pause", "BUFFERING": "Chargement"}
POLICE = "Segoe UI"


def court(texte: str, longueur: int = 48) -> str:
    return texte if len(texte) <= longueur else texte[: longueur - 1] + "…"


class Curseur(ctk.CTkSlider):
    """Curseur qui n'envoie sa valeur qu'une fois le geste terminé."""

    def __init__(self, parent, envoyer, mini=0, **options):
        super().__init__(parent, from_=mini, to=100, width=150, command=self._bouge, **options)
        self._envoyer, self._attente = envoyer, None

    def _bouge(self, _valeur):
        if self._attente:
            self.after_cancel(self._attente)
        self._attente = self.after(350, self._finir)

    def _finir(self):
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
        self._effacement = None
        self.title("OverDomo")
        self.iconbitmap(str(ICONE))
        self.geometry("780x720")
        self.minsize(700, 460)
        self._construire()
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

    def _ouverte(self) -> bool:
        try:
            return bool(self.winfo_exists())
        except tkinter.TclError:
            return False

    # --- Éléments aux couleurs du thème ---

    def _bouton(self, parent, texte, commande=None, principal=False, **options):
        t = self.t
        couleurs = (t.melange(t.action, 0.45), t.melange(t.action, 0.7), t.action) if principal else (
            t.panneau, t.bordure, t.bordure)
        return ctk.CTkButton(
            parent, text=texte, command=commande, height=34, width=options.pop("width", 96), corner_radius=4,
            border_width=1, fg_color=couleurs[0], hover_color=couleurs[1], border_color=couleurs[2],
            text_color=t.texte, text_color_disabled=t.pale, font=(POLICE, 13), **options)

    def _texte(self, parent, texte="", couleur=None, gras=False, taille=13):
        return ctk.CTkLabel(parent, text=texte, anchor="w", text_color=couleur or self.t.texte,
                            font=(POLICE, taille, "bold" if gras else "normal"))

    def _champ(self, parent, exemple):
        t = self.t
        return ctk.CTkEntry(parent, placeholder_text=exemple, height=34, corner_radius=4, border_width=1,
                            fg_color=t.panneau, border_color=t.bordure, text_color=t.texte,
                            placeholder_text_color=t.pale, font=(POLICE, 13))

    def _menu(self, parent, valeurs, commande=None, largeur=150):
        t = self.t
        return ctk.CTkOptionMenu(
            parent, values=valeurs, command=commande, width=largeur, height=34, corner_radius=4,
            fg_color=t.panneau, button_color=t.bordure, button_hover_color=t.melange(t.action, 0.45),
            text_color=t.texte, dropdown_fg_color=t.panneau, dropdown_text_color=t.texte,
            dropdown_hover_color=t.melange(t.action, 0.45), font=(POLICE, 13), dropdown_font=(POLICE, 13))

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
        self._radios = {r["nom"]: r for r in c["radios"]}
        self._lignes, self._effacement = {}, None

        haut = self._ligne(self, padx=20, pady=(16, 8))
        self._texte(haut, "OverDomo", t.titre, True, 20).pack(side="left")
        menu = self._menu(haut, list(THEMES), self._changer_theme, 170)
        menu.set(nom)
        menu.pack(side="right")
        self._texte(haut, "Thème :", t.pale).pack(side="right", padx=8)

        bas = self._ligne(self, side="bottom", padx=20, pady=(4, 12))
        self._texte(bas, f"Version {VERSION}", t.pale).pack(side="left")
        self.b_verifier = self._bouton(bas, "Rechercher une mise à jour", self._verifier, width=200)
        self.b_verifier.pack(side="right")
        self.message = self._texte(self)
        self.message.configure(justify="left", wraplength=720)
        self.message.pack(side="bottom", fill="x", padx=20, pady=4)

        self.zone = ctk.CTkScrollableFrame(self, fg_color=t.fond, corner_radius=0,
                                           scrollbar_button_color=t.bordure, scrollbar_button_hover_color=t.pale)
        self.zone.pack(fill="both", expand=True, padx=(12, 4))

        self.avis = self._ligne(self.zone)
        self.c_google = self._cadre(self.avis, t.action)
        self._texte(self.c_google, "Google n'est pas connecté : c'est nécessaire pour les lumières et objets."
                    ).pack(side="left", padx=12, pady=10)
        self.b_google = self._bouton(self.c_google, "Connecter Google", self._connecter, True, width=140)
        self.b_google.pack(side="right", padx=12, pady=10)
        self.c_maj = self._cadre(self.avis, t.actif)
        self.l_maj = self._texte(self.c_maj)
        self.l_maj.pack(side="left", padx=12, pady=10)
        self.b_maj = self._bouton(self.c_maj, "Mettre à jour", self._installer, True, width=140)
        self.b_maj.pack(side="right", padx=12, pady=10)

        ligne = self._ligne(self.zone, padx=8, pady=(6, 0))
        self.b_envoyer = self._bouton(ligne, "Envoyer", self._envoyer, True)
        self.b_envoyer.pack(side="right", padx=(8, 0))
        self.e_commande = self._champ(ligne, "Ex. : éteins toutes les lumières")
        self.e_commande.pack(side="left", fill="x", expand=True)
        self.e_commande.bind("<Return>", lambda _: self._envoyer())

        self._texte(self.zone, "Lumières et objets", t.titre, True, 15).pack(fill="x", padx=8, pady=(20, 6))
        self.c_appareils = self._cadre(self.zone)
        self.c_appareils.pack(fill="x", padx=8)
        self._remplir_appareils()
        ligne = self._ligne(self.zone, padx=8, pady=(8, 0))
        self.b_ajouter = self._bouton(ligne, "Ajouter", self._ajouter)
        self.b_ajouter.pack(side="right", padx=(8, 0))
        self.k_variable = ctk.CTkCheckBox(
            ligne, text="Intensité réglable", text_color=t.texte, font=(POLICE, 13), checkbox_width=20,
            checkbox_height=20, corner_radius=3, border_width=1, border_color=t.pale, fg_color=t.action,
            hover_color=t.bordure)
        self.k_variable.pack(side="right", padx=(12, 4))
        self.e_nom = self._champ(ligne, "Ex. : la lumière du salon")
        self.e_nom.pack(side="left", fill="x", expand=True)
        self.e_nom.bind("<Return>", lambda _: self._ajouter())

        self._texte(self.zone, "Enceintes", t.titre, True, 15).pack(fill="x", padx=8, pady=(20, 6))
        self.c_enceintes = self._cadre(self.zone)
        self.c_enceintes.pack(fill="x", padx=8, pady=(0, 12))
        self.l_recherche = self._texte(
            self.c_enceintes, "Recherche en cours… Le PC doit être sur le même réseau que l'enceinte.", t.pale)
        self.l_recherche.pack(fill="x", padx=12, pady=12)
        self._actualiser()

    def _remplir_appareils(self):
        for enfant in self.c_appareils.winfo_children():
            enfant.destroy()
        appareils = config.charger()["appareils"]
        if not appareils:
            self._texte(self.c_appareils, "Ajoute un appareil avec le nom que tu dis à voix haute, article compris.",
                        self.t.pale).pack(fill="x", padx=12, pady=12)
        for a in appareils:
            nom, ligne = a["nom"], self._ligne(self.c_appareils, padx=12, pady=8)
            self._texte(ligne, court(nom, 40), gras=True).pack(side="left")
            self._bouton(ligne, "Retirer", lambda n=nom: self._retirer(n), width=70).pack(side="right", padx=(8, 0))
            for texte, action in (("Éteindre", "off"), ("Allumer", "on")):
                b = self._bouton(ligne, texte)
                b.configure(command=lambda n=nom, x=action, b=b: self._google(phrase(n, x), b))
                b.pack(side="right", padx=(8, 0))
            if a.get("variable"):
                curseur = self._curseur(ligne, lambda v, n=nom: self._google(phrase(n, "luminosite", v)), 1)
                curseur.set(50)
                curseur.pack(side="right", padx=8)

    def _creer_enceinte(self, ident):
        cadre = ctk.CTkFrame(self.c_enceintes, fg_color="transparent")
        cadre.pack(fill="x", padx=12, pady=10)
        haut = self._ligne(cadre)
        l = {"nom": self._texte(haut, gras=True), "infos": self._texte(haut, couleur=self.t.pale)}
        l["nom"].pack(side="left")
        l["infos"].pack(side="left", padx=12)
        l["commandes"] = bas = ctk.CTkFrame(cadre, fg_color="transparent")

        def commande(bouton, action, valeur=None):
            self.tache(lambda: self.enceintes.commander(ident, action, valeur), bouton)

        l["volume"] = self._curseur(bas, lambda v: commande(None, "volume", v))
        l["volume"].pack(side="left")
        l["muet"] = self._bouton(bas, "Couper le son", width=112)
        l["muet"].configure(command=lambda: commande(l["muet"], "muet", not l["est_muet"]))
        l["pause"] = self._bouton(bas, "Pause", width=84)
        l["pause"].configure(command=lambda: commande(
            l["pause"], "lecture" if l["etat"] == "PAUSED" else "pause"))
        l["stop"] = self._bouton(bas, "Arrêter", width=76)
        l["stop"].configure(command=lambda: commande(l["stop"], "stop"))
        l["muet"].pack(side="left", padx=(8, 0))
        if self._radios:
            l["lancer"] = self._bouton(bas, "Lancer", width=76)
            l["radio"] = self._menu(bas, list(self._radios), largeur=140)
            l["lancer"].configure(command=lambda: commande(
                l["lancer"], "radio", self._radios[l["radio"].get()]))
            l["lancer"].pack(side="right", padx=(8, 0))
            l["radio"].pack(side="right")
        return l

    # --- Actualisation ---

    def _actualiser(self):
        self._montrer(self.c_google, not self.assistant.connecte())
        maj = self.maj.disponible
        self._montrer(self.c_maj, bool(maj))
        if maj and self.b_maj.cget("state") == "normal":
            self._ecrire(self.l_maj, f"La version {maj['version']} est disponible.")
        # Un cadre vide garderait sinon sa dernière hauteur.
        if self.assistant.connecte() and not maj:
            self.avis.configure(height=1)

        for e in self.enceintes.lister():
            if e["id"] not in self._lignes:
                self.l_recherche.pack_forget()
                self._lignes[e["id"]] = self._creer_enceinte(e["id"])
            l = self._lignes[e["id"]]
            etat = ETATS.get(e["etat"])
            infos = " : ".join(filter(None, (etat, e["titre"]))) if etat else "Inactive"
            self._ecrire(l["nom"], court(e["nom"] or "Enceinte", 30))
            self._ecrire(l["infos"], court(infos) if e["pret"] else "Connexion…")
            self._montrer(l["commandes"], e["pret"], fill="x", pady=(6, 0))
            if not e["pret"]:
                continue
            l["volume"].actualiser(e["volume"])
            l["est_muet"], l["etat"] = e["muet"], e["etat"]
            self._ecrire(l["muet"], "Rétablir le son" if e["muet"] else "Couper le son")
            self._ecrire(l["pause"], "Reprendre" if e["etat"] == "PAUSED" else "Pause")
            for bouton in (l["pause"], l["stop"]):
                self._montrer(bouton, bool(etat), side="left", padx=(8, 0))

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

    # --- Actions ---

    def _google(self, texte, bouton=None, fini=None):
        def reussi(reponse):
            self.dire(reponse or "Commande envoyée. Google n'a pas renvoyé de texte.")
            if fini:
                fini()

        self.tache(lambda: self.assistant.dire(texte), bouton, reussi)

    def _envoyer(self):
        if self.b_envoyer.cget("state") == "normal":
            self._google(self.e_commande.get(), self.b_envoyer, lambda: self.e_commande.delete(0, "end"))

    def _connecter(self):
        self.dire("Autorise OverDomo dans la page Google qui s'ouvre.")
        self.tache(self.assistant.connecter, self.b_google, lambda _: self.dire("Google est connecté."))

    def _ajouter(self):
        try:
            config.ajouter_appareil(self.e_nom.get(), bool(self.k_variable.get()))
        except OverDomoError as e:
            return self.dire(str(e), erreur=True)
        self.e_nom.delete(0, "end")
        self.k_variable.deselect()
        self._remplir_appareils()

    def _retirer(self, nom):
        config.retirer_appareil(nom)
        self._remplir_appareils()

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
