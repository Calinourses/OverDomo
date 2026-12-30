"""Radio, podcast et musique : recherche en direct, favoris et propositions, pour une enceinte ou pour toutes."""

import customtkinter as ctk

from . import OverDomoError, annuaires, dessin, ecoute
from . import appareils as ap

ICONES = {"radio": dessin.RADIO, "google": dessin.RADIO, "podcast": dessin.MICRO, "artiste": dessin.ARTISTE,
          "titre": dessin.NOTE, "libre": dessin.LECTURE, "playlist": dessin.LISTE}
SORTIES = {"type": "sorties", "nom": "Où veux-tu écouter ?"}
LIEUX = {"type": "lieux", "nom": "Où veux-tu continuer ta playlist ?"}
PLAYLIST = {"type": "playlist", "nom": "Ma playlist", "raison": "Tes chanteurs favoris"}
AUTRE = {"type": "autre", "nom": "Composer une autre playlist"}
ENVOI = {"type": "envoi", "nom": "Envoyer dans YouTube Music"}
INVITES = {"Radio": "Nom ou style de radio…", "Podcast": "Nom ou style de podcast…", "Musique": "Artiste ou titre…"}
FAVORIS = {"Radio": ("Mes radios", "d'une radio"), "Podcast": ("Mes podcasts", "d'un podcast"),
           "Musique": ("Mes artistes et titres", "d'un artiste ou d'un titre")}  # titre, et quoi étoiler
ATTENTE = 350  # millisecondes sans rien écrire avant d'interroger les annuaires


class Recherche(ctk.CTkFrame):
    """fenetre garde les favoris, communs à toutes les enceintes. lancer(écoute) s'exécute hors du fil graphique.

    enchainer(titres, rang) joue une playlist ; sans titre, il arrête de suivre celle en cours.
    enceinte() donne le nom exact pour les demandes passant par Google ; sans elle, ces choix sont masqués.
    Sur le PC, musique(choix, texte) lance un artiste ou un titre et dit ce qui joue ; le reste se lance par son adresse.
    """

    def __init__(self, parent, fenetre, lancer, enchainer, enceinte=None, musique=None):
        super().__init__(parent, fg_color="transparent")
        self.fenetre, self._lancer, self._enchainer, self._enceinte = fenetre, lancer, enchainer, enceinte
        self._musique = musique
        self.categorie = "Radio"
        self._texte, self._annuaire, self._emission, self._occupe, self._attente = "", None, None, False, None

        ligne = fenetre._ligne(self, pady=(0, 6))
        categories = [c for c in annuaires.CATEGORIES if enceinte or musique or c != "Musique"]
        self.onglets = fenetre._onglets(ligne, categories, self.choisir, 90 * len(categories))
        self.onglets.set(self.categorie)
        self.onglets.pack(side="left", padx=(0, 8))
        self.services = fenetre._onglets(ligne, list(ecoute.SERVICES), fenetre.choisir_service, 200)
        self.champ = fenetre._entree(ligne, INVITES[self.categorie])
        self.champ.bind("<KeyRelease>", lambda _: self._saisie())
        self.champ.bind("<Return>", lambda _: self._premier())
        self.champ.bind("<Escape>", lambda _: self.ecrire(""))
        self.champ.pack(side="left", fill="x", expand=True)
        self.grille = dessin.Choix(self, fenetre.t, self._agir)
        self.grille.pack(fill="both", expand=True)
        self.montrer()

    # --- Ce qui est affiché ---

    def choisir(self, categorie):
        """Change de catégorie ; ce qui est écrit y est cherché aussitôt."""
        self.categorie = categorie
        self.onglets.set(categorie)
        self.champ.configure(placeholder_text=INVITES[categorie])
        self.fenetre._montrer(self.services, categorie == "Musique" and not self._musique, side="right", padx=(8, 0), before=self.champ)
        self._chercher(self._texte)

    def ecrire(self, texte):
        self.champ.delete(0, "end")
        self.champ.insert(0, texte)
        self._saisie()

    def _saisie(self):
        texte = " ".join(self.champ.get().split())
        if texte != self._texte:
            self._chercher(texte)

    def _chercher(self, texte):
        self._texte, self._annuaire, self._emission = texte, None, None
        if self._attente:
            self.after_cancel(self._attente)
            self._attente = None
        if len(texte) > 1:
            self._attente = self.after(ATTENTE, self._interroger)
        self.montrer()

    def _interroger(self):
        """Complète les résultats immédiats avec les annuaires publics."""
        self._attente, demande = None, (self.categorie, self._texte)

        def chercher():
            try:
                return annuaires.chercher_annuaire(*demande)
            except OverDomoError as e:
                return e

        def recu(resultat):
            if self.winfo_exists() and demande == (self.categorie, self._texte):
                self._annuaire = resultat
                self.montrer(debut=False)

        self.fenetre.tache(chercher, fini=recu)

    def _possibles(self, choix):
        return [c for c in choix if self._enceinte or self._musique or c["type"] != "google"]

    def _resultats(self):
        """Favoris et catalogue d'abord, puis l'annuaire, et de quoi demander à Google ce qui est écrit."""
        proches = [*self.fenetre.favoris_de(self.categorie), *annuaires.CATALOGUE[self.categorie]]
        trouves = annuaires.chercher(self._texte, self._possibles(proches))
        if isinstance(self._annuaire, list):
            trouves += self._annuaire
        trouves = annuaires.uniques(trouves)
        if len(self._texte) > 1 and (self._enceinte and self.categorie != "Podcast"
                                     or self._musique and self.categorie == "Musique"):
            libre = {"type": "libre", "nom": f"« {self._texte} »", "url": "", "id": 0, "styles": [],
                     "raison": "Demander à Google" if self._enceinte else "Écouter ce que je trouve"}
            # En musique, Google comprend ce qui est écrit ; pour une radio, c'est un dernier recours.
            trouves.insert(0 if self.categorie == "Musique" else len(trouves[:3]), libre)
        return trouves

    def _case(self, choix):
        return {"icone": ICONES[choix["type"]], "nom": choix["nom"], "detail": annuaires.detail(choix), "valeur": choix,
                "etoile": None if choix["type"] in ("libre", "playlist") else self.fenetre.est_favori(choix),
                "fleche": choix["type"] in ("podcast", "playlist")}

    def _sections(self):
        if self._emission and self._emission[0] is SORTIES:
            actuelle = self.fenetre.pc.sortie["id"]
            return [{"titre": SORTIES["nom"], "retour": True, "aide": "Je cherche les sorties audio…", "cases": [
                {"icone": dessin.COCHE if s["id"] == actuelle else dessin.CASQUE if s["casque"] else dessin.HAUT_PARLEUR
                 if s["id"] else dessin.PC, "nom": s["nom"], "detail": s["detail"], "valeur": s}
                for s in self._emission[1] or ()]}]
        if self._emission and self._emission[0] is LIEUX:
            return [{"titre": LIEUX["nom"], "retour": True, "aide": "Aucune autre enceinte n'est prête.", "cases": [
                {"icone": lieu["icone"], "nom": lieu["nom"], "detail": lieu["detail"], "valeur": lieu}
                for lieu in self._emission[1] or ()]}]
        if self._emission and self._emission[0] is PLAYLIST:
            autre = {"icone": dessin.ACTUALISER, "nom": AUTRE["nom"], "detail": "D'autres titres de tes chanteurs", "valeur": AUTRE}
            envoi = {"icone": dessin.ENVOI, "nom": ENVOI["nom"], "detail": "La retrouver sur tous tes appareils", "valeur": ENVOI}
            return [{"titre": PLAYLIST["nom"], "retour": True, "cases": [envoi, autre, *map(self._case, self._emission[1])]}]
        if self._emission:
            choix, episodes = self._emission
            return [{"titre": choix["nom"], "retour": True, "colonnes": 1, "aide": "Chargement des épisodes…", "cases": [
                {"icone": dessin.LECTURE, "nom": e["nom"], "detail": e["jour"], "valeur": e} for e in episodes or ()]}]
        if self._texte:
            aide = ("Continue à écrire…" if len(self._texte) < 2 else "Je cherche…" if self._annuaire is None
                    else str(self._annuaire) if isinstance(self._annuaire, OverDomoError) else "Rien trouvé.")
            return [{"titre": "Résultats", "cases": [self._case(c) for c in self._resultats()], "aide": aide}]
        favoris, propositions = self.fenetre.favoris_de(self.categorie), self.fenetre.propositions.get(self.categorie)
        titre, quoi = FAVORIS[self.categorie]
        return [
            {"titre": titre, "cases": [self._case(c) for c in [PLAYLIST] * (self.categorie == "Musique" and bool(favoris))
                                       + self._possibles(favoris)],
             "aide": f"Clique sur l'étoile {quoi} : ton favori restera ici, et je te proposerai ce qui y ressemble."},
            {"titre": annuaires.titre_propositions(self.categorie, favoris),
             # Un favori tout juste ajouté en sort sans attendre les nouvelles propositions.
             "cases": [self._case(c) for c in self._possibles(propositions or ()) if not self.fenetre.est_favori(c)],
             "aide": "Je cherche…" if propositions is None
                     else "Pas de proposition pour l'instant : l'annuaire ne répond pas."}]

    def montrer(self, debut=True):
        self.fenetre.proposer(self.categorie)
        self.services.set(self.fenetre.service)
        self.grille.montrer(self._sections(), debut)

    # --- Actions ---

    def _agir(self, action, valeur):
        if action == "survol":
            self.fenetre.dire(valeur or "")
        elif action == "etoile":
            self.fenetre.basculer_favori(valeur)
        elif action == "retour":
            self._emission = None
            self.montrer()
        elif self._emission and self._emission[0] is SORTIES:
            self._emission = None
            self.montrer()
            self.fenetre.choisir_sortie(valeur)
        elif self._emission and self._emission[0] is LIEUX:
            self._emission = None
            self.montrer()
            self._envoyer(valeur["id"])
        elif valeur is ENVOI:
            self.fenetre._ouvrir(("import",))
        elif valeur is AUTRE or valeur is PLAYLIST and action == "ouvrir":
            self._composer(self._montrer_playlist, valeur is AUTRE)
        elif valeur is PLAYLIST:
            self._composer(self._enchainer)
        elif self._emission and self._emission[0] is PLAYLIST:
            self._enchainer(self._emission[1], self._emission[1].index(valeur))  # à partir de ce titre
        elif action == "ouvrir":
            self._ouvrir(valeur)
        elif "jour" in valeur:
            self._jouer(f"Je lance {valeur['nom']}…", lambda: valeur)  # épisode
        elif valeur["type"] == "podcast":
            self._jouer(f"Je lance le dernier épisode de {valeur['nom']}…", lambda: ecoute.episodes(valeur["url"])[0])
        elif valeur["type"] == "radio":
            self._jouer(f"Je lance {valeur['nom']}…", lambda: {
                "nom": valeur["nom"], "url": valeur["url"], "type": valeur.get("format", "audio/mpeg")})
        elif self._musique and annuaires.categorie(valeur) == "Musique":
            self._enchainer(())
            texte = self._texte
            self._faire(f"Je lance {valeur['nom']}…", lambda: self._musique(valeur, texte), self.fenetre.dire)
        elif self._musique:
            self._jouer(f"Je cherche {valeur['nom']}…", lambda: annuaires.radio_directe(valeur["nom"]))
        else:
            self._demander(valeur)

    def _premier(self):
        cases = self._sections()[0]["cases"]
        if self._texte and cases:
            self._agir("lancer", cases[0]["valeur"])

    def _faire(self, annonce, travail, fini):
        """Une seule écoute à la fois, même en cliquant deux fois."""
        if self._occupe:
            return
        self._occupe = True
        self.fenetre.dire(annonce)

        def executer():
            try:
                return travail()
            finally:
                self._occupe = False

        self.fenetre.tache(executer, fini=fini)

    def _composer(self, fini, autre=False):
        """Donne la playlist à fini : la dernière composée, ou une nouvelle."""
        if self.fenetre.playlist and not autre:
            return fini(self.fenetre.playlist)
        favoris = self.fenetre.favoris_de("Musique")

        def composee(titres):
            self.fenetre.playlist = titres
            if not titres:
                self.fenetre.dire("Aucun titre trouvé pour ces favoris.", erreur=True)
            elif self.winfo_exists():
                self.fenetre.dire("")
                fini(titres)

        self._faire("Je compose ta playlist…", lambda: annuaires.composer(favoris), composee)

    def _montrer_playlist(self, titres):
        self._emission = PLAYLIST, titres
        self.montrer()

    def _jouer(self, annonce, trouver):
        self._enchainer(())
        def lancer():
            media = trouver()
            self._lancer(media)
            return media["nom"]

        self._faire(annonce, lancer, lambda nom: self.fenetre.dire(f"Lecture : {nom}"))

    def _demander(self, choix):
        """Fait lancer par Google une radio, un artiste ou un titre, et affiche sa réponse."""
        self._enchainer(())
        nom = self._texte if choix["type"] == "libre" else choix["nom"]
        if annuaires.categorie(choix) == "Radio" or self.categorie == "Radio":
            phrase = ecoute.demande_radio(nom, self._enceinte())
        else:
            phrase = ecoute.demande_musique(nom, self.fenetre.service, self._enceinte(), choix.get("artiste", ""))

        def reussi(reponse):
            if choix["type"] == "titre" and "station" in reponse.lower():
                reponse = ecoute.STATION.format(self.fenetre.service)
            self.fenetre.dire(reponse or "Google n'a pas répondu. Si rien ne démarre, réessaie.",
                              erreur=not reponse or ap.refus(reponse))

        self._faire("Je demande à Google…", lambda: self.fenetre.demander(phrase), reussi)

    def choisir_sortie(self):
        """Montre les sorties audio du PC à la place des écoutes."""
        self._ouvrir(SORTIES, self.fenetre.pc.sorties)

    def choisir_lieu(self, lieux, envoyer):
        """Montre les enceintes où continuer la playlist ; envoyer(id) reçoit celle qui est choisie."""
        self._emission, self._envoyer = (LIEUX, lieux), envoyer
        self.montrer()

    def _ouvrir(self, choix, trouver=None):
        """Montre les derniers épisodes d'un podcast, ou ce que donne trouver()."""
        attendue = self._emission = choix, None
        self.montrer()

        def lire():
            try:
                return trouver() if trouver else ecoute.episodes(choix["url"])
            except OverDomoError as e:
                return e

        def recus(resultat):
            if not self.winfo_exists() or self._emission is not attendue:
                return  # le thème a changé, ou l'utilisateur est revenu en arrière
            echec = isinstance(resultat, OverDomoError)
            self._emission = None if echec else (choix, resultat)
            self.montrer()
            if echec:
                self.fenetre.dire(str(resultat), erreur=True)

        self.fenetre.tache(lire, fini=recus)
