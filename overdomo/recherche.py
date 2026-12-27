"""Recherche en direct de radios et de podcasts, avec favoris et suggestions, pour une enceinte ou pour toutes."""

import customtkinter as ctk

from . import OverDomoError, dessin, ecoute

ICONES = {"radio": dessin.RADIO, "google": dessin.RADIO, "podcast": dessin.MICRO}
ATTENTE = 350  # millisecondes sans rien écrire avant d'interroger l'annuaire


class Recherche(ctk.CTkFrame):
    """fenetre garde les favoris, communs à toutes les enceintes. lancer(écoute) s'exécute hors du fil graphique.

    enceinte() donne le nom exact pour les demandes passant par Google ; sans elle, ces choix sont masqués.
    """

    def __init__(self, parent, fenetre, lancer, enceinte=None):
        super().__init__(parent, fg_color="transparent")
        self.fenetre, self._lancer, self._enceinte = fenetre, lancer, enceinte
        self._texte, self._annuaire, self._emission, self._occupe, self._attente = "", None, None, False, None

        ligne = fenetre._ligne(self, pady=(0, 6))
        self.boutons = {}
        if enceinte:
            for nom in reversed(("Autre radio", *ecoute.SERVICES)):
                self.boutons[nom] = fenetre._bouton(ligne, nom, lambda n=nom: self._demander(n), width=112)
                self.boutons[nom].pack(side="right", padx=(8, 0))
        self.champ = fenetre._entree(ligne, "Radio, podcast, style, titre ou artiste…" if enceinte
                                     else "Radio, podcast ou style…")
        self.champ.bind("<KeyRelease>", lambda _: self._saisie())
        self.champ.bind("<Return>", lambda _: self._premier())
        self.champ.bind("<Escape>", lambda _: self.ecrire(""))
        self.champ.pack(side="left", fill="x", expand=True)
        self.grille = dessin.Choix(self, fenetre.t, self._agir)
        self.grille.pack(fill="both", expand=True)
        self.montrer()

    # --- Ce qui est affiché ---

    def ecrire(self, texte):
        self.champ.delete(0, "end")
        self.champ.insert(0, texte)
        self._saisie()

    def _saisie(self):
        texte = " ".join(self.champ.get().split())
        if texte == self._texte:
            return
        self._texte, self._annuaire, self._emission = texte, None, None
        if self._attente:
            self.after_cancel(self._attente)
            self._attente = None
        if len(texte) > 1:
            self._attente = self.after(ATTENTE, self._interroger)
        self.montrer()

    def _interroger(self):
        """Complète les résultats immédiats avec l'annuaire public de podcasts."""
        self._attente, texte = None, self._texte

        def chercher():
            try:
                return ecoute.chercher_annuaire(texte)
            except OverDomoError as e:
                return e

        def recu(resultat):
            if self.winfo_exists() and texte == self._texte:
                self._annuaire = resultat
                self.montrer(debut=False)

        self.fenetre.tache(chercher, fini=recu)

    def _possibles(self, choix):
        return [c for c in choix if self._enceinte or c["type"] != "google"]

    def _resultats(self):
        favoris = self.fenetre.favoris
        connus = {ecoute.cle(c) for c in favoris}
        trouves = ecoute.chercher(self._texte, self._possibles(
            [*favoris, *(c for c in ecoute.CATALOGUE if ecoute.cle(c) not in connus)]))
        vus = {ecoute.cle(c) for c in trouves}
        if isinstance(self._annuaire, list):
            trouves += [c for c in self._annuaire if ecoute.cle(c) not in vus]
        return trouves

    def _case(self, choix):
        return {"icone": ICONES[choix["type"]], "nom": choix["nom"], "detail": ecoute.detail(choix), "valeur": choix,
                "etoile": self.fenetre.est_favori(choix), "fleche": choix["type"] == "podcast"}

    def _sections(self):
        if self._emission:
            choix, episodes = self._emission
            return [{"titre": choix["nom"], "retour": True, "colonnes": 1, "aide": "Chargement des épisodes…", "cases": [
                {"icone": dessin.LECTURE, "nom": e["nom"], "detail": e["jour"], "valeur": e} for e in episodes or ()]}]
        if self._texte:
            cases = [self._case(c) for c in self._resultats()]
            if isinstance(self._annuaire, OverDomoError):
                aide = str(self._annuaire)
            elif self._annuaire is None:
                aide = "Je cherche…" if len(self._texte) > 1 else "Continue à écrire…"
            else:
                aide = "Rien trouvé."
                if self._enceinte:
                    aide += " « Autre radio », YouTube Music et Spotify demandent à Google de lancer ce que tu as écrit."
            return [{"titre": "Résultats", "cases": cases, "aide": aide}]
        favoris = {"titre": "Mes favoris", "cases": [self._case(c) for c in self._possibles(self.fenetre.favoris)],
                   "aide": "Clique sur l'étoile d'une radio ou d'un podcast pour le garder ici. "
                           "Je te proposerai ensuite des podcasts du même style."}
        poids, noms = ecoute.gouts(self.fenetre.favoris)
        if not noms:
            return [favoris, {"titre": "Radios et podcasts",
                              "cases": [self._case(c) for c in self._possibles(ecoute.CATALOGUE)]}]
        proposes = self.fenetre.suggestions
        return [favoris, {
            "titre": "Pour toi : " + ", ".join(noms[s] for s in list(poids)[:3]),
            "cases": [self._case(c) for c in proposes or ()],
            "aide": "Je cherche des podcasts du même style…" if proposes is None
                    else "Pas de suggestion pour l'instant : l'annuaire des podcasts ne répond pas."}]

    def montrer(self, debut=True):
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
        elif action == "ouvrir":
            self._ouvrir(valeur)
        elif "jour" in valeur:
            self._jouer(f"Je lance {valeur['nom']}…", lambda: valeur)  # épisode
        elif valeur["type"] == "google":
            self._demander("Autre radio", valeur["nom"])
        elif valeur["type"] == "podcast":
            self._jouer(f"Je lance le dernier épisode de {valeur['nom']}…", lambda: ecoute.episodes(valeur["url"])[0])
        else:
            self._jouer(f"Je lance {valeur['nom']}…", lambda: {"nom": valeur["nom"], "url": valeur["url"]})

    def _premier(self):
        cases = self._sections()[0]["cases"]
        if self._texte and cases:
            self._agir("lancer", cases[0]["valeur"])

    def _jouer(self, annonce, trouver):
        if self._occupe:
            return
        self._occupe = True
        self.fenetre.dire(annonce)

        def executer():
            try:
                media = trouver()
                self._lancer(media)
                return media["nom"]
            finally:
                self._occupe = False

        self.fenetre.tache(executer, fini=lambda nom: self.fenetre.dire(f"Lecture : {nom}"))

    def _ouvrir(self, choix):
        """Montre les derniers épisodes d'un podcast."""
        attendue = self._emission = choix, None
        self.montrer()

        def lire():
            try:
                return ecoute.episodes(choix["url"])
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

    def _demander(self, service, texte=None):
        """Fait lancer par Google une radio, un titre ou un artiste."""
        texte = texte or self._texte
        if not texte:
            return self.fenetre.dire("Écris d'abord une radio, un titre ou un artiste.", erreur=True)
        phrase = (ecoute.demande_radio(texte, self._enceinte()) if service == "Autre radio"
                  else ecoute.demande_musique(texte, service, self._enceinte()))
        self.fenetre.demander(phrase, self.boutons[service])
