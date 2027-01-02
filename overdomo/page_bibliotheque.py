"""Toutes les playlists du compte YouTube Music : la liste, une nouvelle, une seule avec ses titres, et l'ajout de titres."""

import webbrowser

import customtkinter as ctk

from . import dessin
from .bibliotheque import ACCES
from .page_playlist import nom_valable, pluriel

DESCRIPTION_MAX = 5000  # caractères, chez YouTube
MONTREES = 15  # playlists nommées dans la question, avant une suppression
CODES = {texte: code for code, texte in ACCES.items()}


def _court(nom: str, longueur: int = 40) -> str:
    return nom if len(nom) <= longueur else nom[:longueur - 1] + "…"


class _Page(ctk.CTkFrame):
    """Un retour, un titre, et ce que montre() redessine deux fois par seconde."""

    def __init__(self, parent, fenetre, titre, retour):
        super().__init__(parent, fg_color="transparent")
        self.fenetre, self.biblio = fenetre, fenetre.bibliotheque
        self.haut = fenetre._ligne(self, pady=(0, 10))
        fenetre._bouton(self.haut, "‹  Retour", lambda: fenetre._ouvrir(retour), width=100).pack(side="left")
        self.l_titre, self.l_etat = fenetre._texte(self.haut, titre, gras=True, taille=16), fenetre._texte(self.haut, couleur=fenetre.t.pale)
        self.l_titre.pack(side="left", padx=(14, 0))
        self.l_etat.pack(side="left", padx=(12, 0))

    def _suivre(self):
        if self.winfo_exists():
            self._montrer()
            self.after(400, self._suivre)

    def _bouton(self, parent, texte, commande, principal=False, width=96, **pack):
        b = self.fenetre._bouton(parent, texte, commande, principal, width=width)
        b.pack(**{"side": "left", "padx": (0, 8), **pack})
        return b

    def _acces(self, parent, commande=None):
        return self.fenetre._onglets(parent, list(CODES), commande, 330)

    def _champs(self, p, description="", acces="private"):
        """Lignes « Description » et « Accès » d'un panneau."""
        f = self.fenetre
        self.description = f._entree(self._ligne(p, "Description"), "Facultative")
        if description:
            self.description.insert(0, description)
        self.description.pack(side="left", fill="x", expand=True)
        ligne = self._ligne(p, "Accès")
        self.acces = self._acces(ligne)
        self.acces.set(ACCES[acces])
        self.acces.pack(side="left")
        return ligne

    def _ligne(self, p, texte):
        ligne = self.fenetre._ligne(p, pady=4)
        etiquette = self.fenetre._texte(ligne, texte, self.fenetre.t.pale)
        etiquette.configure(width=90)
        etiquette.pack(side="left")
        return ligne

    def _decrite(self):
        return self.description.get().replace("<", "").replace(">", "").strip()[:DESCRIPTION_MAX]

    def _changer(self, annonce, travail, reussi, bouton=None):
        """Un changement sur YouTube ; reussi(résultat) est appelé même si la page a été quittée entre-temps."""
        self.fenetre.dire(annonce)
        self.fenetre.tache(travail, bouton, reussi)

    def _avancement(self):
        fait = self.biblio.avancement
        return f"{fait[0]} sur {fait[1]}…" if fait and fait[1] > 1 else ""

    def _activer(self, boutons, oui):
        for b in boutons:
            if (b.cget("state") == "normal") != bool(oui):
                b.configure(state="normal" if oui else "disabled")


class PageListes(_Page):
    """Un clic ouvre une playlist ; les cases cochées en changent plusieurs à la fois."""

    def __init__(self, parent, fenetre, cochees=(), relire=False):
        super().__init__(parent, fenetre, "Mes playlists", None)
        self.cochees, self._echec = set(cochees), False
        self._bouton(self.haut, "Nouvelle playlist", lambda: fenetre._ouvrir(("nouvelle",)), True, 150, side="right", padx=(8, 0))
        self.b_lire = self._bouton(self.haut, "Actualiser", self._lire, side="right", padx=0)
        bas = fenetre._ligne(self, side="bottom", pady=(8, 0))
        self.b_tout = self._bouton(bas, "Tout cocher", self._tout, width=110)
        self.b_ajouter = self._bouton(bas, "Ajouter des titres", self._ajouter, width=140)
        self.acces = self._acces(bas, self._partager)
        self.acces.pack(side="left")
        self.b_supprimer = self._bouton(bas, "Supprimer…", self._supprimer, side="right", padx=0)
        self.grille = dessin.Choix(self, fenetre.t, self._agir)
        self.grille.pack(fill="both", expand=True)
        if relire or self.biblio.listes is None:
            self._lire()
        self._suivre()

    def _lire(self):
        def lire():
            self._echec = True  # le reste si la lecture n'aboutit pas
            self.biblio.lire()
            self._echec = False

        self.fenetre.tache(lire, self.b_lire)

    def _choisies(self):
        return [p for p in self.biblio.listes or () if p["id"] in self.cochees]

    def _montrer(self):
        f, listes, occupee = self.fenetre, self.biblio.listes, self.biblio.occupee
        choisies, suivie = self._choisies(), f.importation.suivi["playlist"]
        self.cochees = {p["id"] for p in choisies}
        f._ecrire(self.l_etat, self._avancement() or ("" if listes is None else str(len(listes))))
        self.grille.montrer([{
            "titre": f"{len(choisies)} cochée{'s' * (len(choisies) > 1)} sur {len(listes)}" if choisies
                     else "Clique sur une playlist pour l'ouvrir, ou coche celles à changer ensemble",
            "aide": ("YouTube n'a pas répondu : clique sur « Actualiser »." if self._echec else "Je lis tes playlists…")
                    if listes is None else "Aucune playlist dans ce compte. Clique sur « Nouvelle playlist ».",
            "cases": [{"icone": dessin.LISTE, "nom": p["nom"], "coche": p["id"] in self.cochees, "valeur": p["id"],
                       "detail": " · ".join(filter(None, (pluriel(p["titres"], "titre"), ACCES.get(p["acces"], ""),
                                                          "suit tes favoris" if p["id"] == suivie else "")))}
                      for p in listes or ()]}], debut=False)
        f._ecrire(self.b_tout, "Tout décocher" if listes and len(choisies) == len(listes) else "Tout cocher")
        self._activer([self.b_tout], bool(listes))
        self._activer((self.b_ajouter, self.acces, self.b_supprimer), bool(choisies) and not occupee)
        communs = {p["acces"] for p in choisies}
        self.acces.set(ACCES.get(communs.pop(), "") if len(communs) == 1 else "")

    def _agir(self, action, ident):
        if action == "survol":
            self.fenetre.dire(ident or "")
        elif action == "cocher":
            self.cochees ^= {ident}
            self._montrer()
        else:
            self.fenetre._ouvrir(("titres", ident))

    def _tout(self):
        toutes = {p["id"] for p in self.biblio.listes}
        self.cochees = set() if self.cochees == toutes else toutes
        self._montrer()

    def _ajouter(self):
        self.fenetre._ouvrir(("ajout", tuple(p["id"] for p in self._choisies())))

    def _partager(self, acces):
        idents = [p["id"] for p in self._choisies()]
        self._changer("Je change l'accès…", lambda: self.biblio.partager(idents, CODES[acces]),
                      lambda _: self.fenetre.dire(f"Accès changé pour {pluriel(len(idents), 'playlist')} : {acces.lower()}."))

    def _supprimer(self):
        supprimer(self.fenetre, self._choisies(), lambda: None)


def supprimer(fenetre, playlists, fini):
    """Demande confirmation en nommant chaque playlist, puis les supprime de YouTube."""
    n, biblio = len(playlists), fenetre.bibliotheque
    noms = [f"•  {p['nom']} ({pluriel(p['titres'], 'titre')})" for p in playlists[:MONTREES]]
    if n > MONTREES:
        noms.append(f"•  et {n - MONTREES} autre{'s' * (n - MONTREES > 1)}")
    suivie = any(p["id"] == fenetre.importation.suivi["playlist"] for p in playlists)
    if not fenetre._question(
            f"Supprimer {pluriel(n, 'playlist')}", "Supprimer de YouTube et de YouTube Music ?\n\n" + "\n".join(noms)
            + "\n\nC'est définitif : YouTube ne permet pas de les récupérer." + (
                " « Ma playlist » reste dans OverDomo, seule sa copie est supprimée." if suivie else ""), "Supprimer"):
        return

    def reussi(_):
        fenetre.dire(f"{pluriel(n, 'playlist')} supprimée{'s' * (n > 1)}.")
        fini()

    fenetre.dire("Je supprime…")
    fenetre.tache(lambda: biblio.supprimer([p["id"] for p in playlists]), fini=reussi)


class PageNouvelle(_Page):
    """Une ou plusieurs playlists d'un coup : un nom par ligne."""

    def __init__(self, parent, fenetre):
        super().__init__(parent, fenetre, "Nouvelle playlist", ("bibliotheque",))
        f, t = fenetre, fenetre.t
        cadre, p = f._panneau(self)
        cadre.pack(fill="x")
        ligne = self._ligne(p, "Nom")
        self.noms = ctk.CTkTextbox(
            ligne, height=120, corner_radius=4, border_width=1, font=(dessin.POLICE, 13), text_color=t.texte,
            fg_color=t.melange(t.bordure, 0.4), border_color=t.bordure, wrap="none", activate_scrollbars=False)
        self.noms.pack(side="left", fill="x", expand=True)
        self.noms.bind("<KeyRelease>", lambda _: self._montrer())
        f._texte(p, "Un nom par ligne : tu peux en créer plusieurs d'un coup.", t.pale, taille=12).pack(anchor="w", padx=(90, 0))
        ligne = self._champs(p)
        self.b_creer = self._bouton(ligne, "Créer", self._creer, True, 130, side="right", padx=0)
        aide = f._texte(p, "Privée : toi seul. Non répertoriée : ceux qui ont le lien. Publique : tout le monde.", t.pale, taille=12)
        aide.pack(anchor="w", padx=(90, 0))
        self.noms.focus_set()
        self._suivre()

    def _lus(self):
        return list(dict.fromkeys(filter(None, map(nom_valable, self.noms.get("1.0", "end").splitlines()))))

    def _montrer(self):
        n = len(self._lus())
        self.fenetre._ecrire(self.l_etat, self._avancement())
        self.fenetre._ecrire(self.b_creer, f"Créer {n} playlists" if n > 1 else "Créer")
        self._activer([self.b_creer], n and not self.biblio.occupee)

    def _creer(self):
        f, noms, description, acces = self.fenetre, self._lus(), self._decrite(), CODES[self.acces.get()]

        def reussi(crees):
            f.dire(f"« {_court(noms[0])} » est créée." if len(noms) == 1 else f"{len(noms)} playlists créées.")
            if self.winfo_exists():  # prêtes à recevoir des titres
                f._ouvrir(("titres", crees[0]) if len(crees) == 1 else ("bibliotheque", crees))

        self._changer("Je crée…", lambda: self.biblio.creer(noms, description, acces), reussi, self.b_creer)


class PageTitres(_Page):
    """Une playlist : son nom, sa description, son accès, et l'ordre de ses titres."""

    def __init__(self, parent, fenetre, ident):
        f, p = fenetre, fenetre.bibliotheque.trouver(ident)
        super().__init__(parent, fenetre, _court(p["nom"]), ("bibliotheque",))
        self.ident, self.coches, self._place = ident, set(), False  # _place : le prochain clic dit où ranger les titres cochés
        self._bouton(self.haut, "Ajouter des titres", lambda: f._ouvrir(("ajout", (ident,))), True, 150, side="right", padx=(8, 0))
        self._bouton(self.haut, "Voir", self._voir, width=70, side="right", padx=0)

        cadre, interieur = f._panneau(self)
        cadre.pack(fill="x", pady=(0, 10))
        self.nom = f._entree(self._ligne(interieur, "Nom"))
        self.nom.insert(0, p["nom"])
        self.nom.pack(side="left", fill="x", expand=True)
        ligne = self._champs(interieur, p["description"], p["acces"])
        self.b_enregistrer = self._bouton(ligne, "Enregistrer", self._enregistrer, width=110, side="right", padx=0)
        self.b_supprimer = self._bouton(ligne, "Supprimer…", self._supprimer, side="right")
        for champ in (self.nom, self.description):
            champ.bind("<Return>", lambda _: self.b_enregistrer.invoke())

        bas = f._ligne(self, side="bottom", pady=(8, 0))
        self.b_tout = self._bouton(bas, "Tout cocher", self._tout, width=110)
        self.b_debut = self._bouton(bas, "Mettre au début", lambda: self._placer(self._premier()), width=130)
        self.b_avant = self._bouton(bas, "Placer avant…", self._choisir_place, width=130)
        self.b_fin = self._bouton(bas, "Mettre à la fin", lambda: self._placer(None), width=130)
        self.b_retirer = self._bouton(bas, "Retirer", self._retirer, side="right", padx=0)
        self.grille = dessin.Choix(self, f.t, self._agir)
        self.grille.pack(fill="both", expand=True)
        f.tache(lambda: self.biblio.lire_titres(ident))
        self._suivre()

    def _titres(self):
        return self.biblio.contenus.get(self.ident)

    def _choisis(self):
        return [t["element"] for t in self._titres() or () if t["element"] in self.coches]

    def _premier(self):
        return next((t["element"] for t in self._titres() if t["element"] not in self.coches), None)

    def _saisi(self):
        """Nom, description et accès écrits ; rien si le nom est vide ou si tout est déjà enregistré."""
        p = self.biblio.trouver(self.ident)
        saisi = nom_valable(self.nom.get()), self._decrite(), CODES[self.acces.get()]
        return saisi if p and saisi[0] and saisi != (p["nom"], p["description"], p["acces"]) else None

    def _montrer(self):
        f, p, titres, libre = self.fenetre, self.biblio.trouver(self.ident), self._titres(), not self.biblio.occupee
        if not p:
            return
        self.coches = set(self._choisis())
        n = len(self.coches)
        self._place = self._place and bool(n)
        f._ecrire(self.l_titre, _court(p["nom"]))
        f._ecrire(self.l_etat, self._avancement() or pluriel(p["titres"], "titre"))
        self.grille.montrer([{
            "titre": "Clique sur le titre qui doit venir juste après" if self._place
                     else f"{n} coché{'s' * (n > 1)} sur {len(titres)}" if n else "Coche les titres à déplacer ou à retirer",
            "aide": "Je lis les titres…" if titres is None else "Elle est vide. Clique sur « Ajouter des titres ».",
            "cases": [{"icone": dessin.NOTE, "nom": t["nom"], "detail": f"{rang}. {t['artiste']}".strip(), "valeur": t["element"],
                       "coche": t["element"] in self.coches} for rang, t in enumerate(titres or (), 1)]}], debut=False)
        f._ecrire(self.b_tout, "Tout décocher" if titres and n == len(titres) else "Tout cocher")
        f._ecrire(self.b_avant, "Annuler" if self._place else "Placer avant…")
        self._activer([self.b_tout], bool(titres))
        self._activer((self.b_debut, self.b_avant, self.b_fin), libre and 0 < n < len(titres or ()))
        self._activer([self.b_retirer], libre and n > 0)
        self._activer([self.b_enregistrer], libre and self._saisi())
        self._activer([self.b_supprimer], libre)

    def _agir(self, action, element):
        if action == "survol":
            self.fenetre.dire(element or "")
        elif not self._place:
            self.coches ^= {element}
            self._montrer()
        elif element in self.coches:
            self.fenetre.dire("Clique sur un titre qui n'est pas coché.", erreur=True)
        else:
            self._placer(element)

    def _tout(self):
        tous = {t["element"] for t in self._titres()}
        self.coches = set() if self.coches == tous else tous
        self._montrer()

    def _choisir_place(self):
        self._place = not self._place
        self._montrer()

    def _placer(self, avant):
        self._place, elements = False, self._choisis()
        self._changer("Je déplace…", lambda: self.biblio.placer(self.ident, elements, avant),
                      lambda _: self.fenetre.dire(f"{pluriel(len(elements), 'titre')} déplacé{'s' * (len(elements) > 1)}."))

    def _retirer(self):
        elements, n = self._choisis(), len(self.coches)
        if n > 1 and not self.fenetre._question(
                f"Retirer {n} titres", f"Retirer {n} titres de « {_court(self.biblio.trouver(self.ident)['nom'])} » ?", "Retirer"):
            return
        self._changer("Je retire…", lambda: self.biblio.retirer(self.ident, elements),
                      lambda _: self.fenetre.dire(f"{pluriel(n, 'titre')} retiré{'s' * (n > 1)}."))

    def _enregistrer(self):
        nom, description, acces = self._saisi()
        self._changer("J'enregistre…", lambda: self.biblio.modifier(self.ident, nom, description, acces),
                      lambda _: self.fenetre.dire(f"« {_court(nom)} » est enregistrée."))

    def _supprimer(self):
        supprimer(self.fenetre, [self.biblio.trouver(self.ident)],
                  lambda: self.winfo_exists() and self.fenetre._ouvrir(("bibliotheque",)))

    def _voir(self):
        webbrowser.open(f"https://music.youtube.com/playlist?list={self.ident}")


class PageAjout(_Page):
    """Cherche un titre sur YouTube Music ; un clic l'ajoute à une ou plusieurs playlists."""

    def __init__(self, parent, fenetre, idents):
        self.idents, biblio = idents, fenetre.bibliotheque
        seule = len(idents) == 1
        super().__init__(parent, fenetre, "Ajouter à " + (f"« {_court(biblio.trouver(idents[0])['nom'])} »" if seule
                                                          else pluriel(len(idents), "playlist")),
                         ("titres", idents[0]) if seule else ("bibliotheque", idents))
        self._pistes, self._texte, self._attente, self._faits = None, None, [], set()  # _attente : titres cliqués, pas encore ajoutés
        ligne = fenetre._ligne(self, pady=(0, 10))
        self.b_chercher = self._bouton(ligne, "Chercher", self._chercher, True, 110, side="right", padx=(8, 0))
        self.champ = fenetre._entree(ligne, "Titre, artiste, ou lien YouTube, puis Entrée")
        self.champ.bind("<Return>", lambda _: self._chercher())
        self.champ.pack(side="left", fill="x", expand=True)
        self.grille = dessin.Choix(self, fenetre.t, self._agir)
        self.grille.pack(fill="both", expand=True)
        self.after(50, self.champ.focus_set)
        self._suivre()

    def destroy(self):
        if not self.biblio.envoi.en_cours:  # la mise à jour de « Ma playlist » se sert de la même page
            self.biblio.envoi.page.liberer()
        super().destroy()

    def _montrer(self):
        self.fenetre._ecrire(self.l_etat, f"{len(self._attente)} en attente…" if self._attente else self._avancement())
        en_attente = {p["id"] for p in self._attente}
        self.grille.montrer([{
            "titre": "Résultats : un clic ajoute le titre" if self._pistes else "Résultats",
            "aide": "Écris ce que tu cherches, puis appuie sur Entrée." if self._texte is None
                    else "Je cherche sur YouTube Music…" if self._pistes is None else "Rien trouvé.",
            "cases": [{"icone": dessin.COCHE if p["id"] in self._faits else dessin.NOTE, "survol": dessin.PLUS, "nom": p["titre"],
                       "detail": "Ajouté" if p["id"] in self._faits else "J'ajoute…" if p["id"] in en_attente else p["detail"],
                       "valeur": p} for p in self._pistes or ()]}], debut=False)

    def _chercher(self):
        texte = " ".join(self.champ.get().split())
        if not texte:
            return
        self._texte, self._pistes = texte, None
        self._montrer()

        def chercher():
            try:
                return texte, self.biblio.chercher(texte)
            except Exception:
                if self._texte == texte:
                    self._texte = None
                raise

        def trouve(resultat):
            if self.winfo_exists() and resultat[0] == self._texte:
                self._pistes = resultat[1]
                self._montrer()

        self.fenetre.tache(chercher, fini=trouve)

    def _agir(self, action, piste):
        if action == "survol":
            self.fenetre.dire(piste or "")
        elif piste["id"] in self._faits:
            self.fenetre.dire("Ce titre vient d'être ajouté.")
        elif piste not in self._attente:
            self._attente.append(piste)
            self._montrer()
            if len(self._attente) == 1:
                self._suivant()

    def _suivant(self):
        """Ajoute les titres cliqués l'un après l'autre, même si la page est quittée avant la fin."""
        piste, f = self._attente[0], self.fenetre

        def ajouter():
            try:
                self.biblio.ajouter(self.idents, piste)
            except Exception:
                self._attente.clear()
                raise

        def reussi(_):
            self._faits.add(piste["id"])
            del self._attente[0]
            f.dire(f"« {_court(piste['titre'])} » est ajouté.")
            if self._attente:
                self._suivant()

        f.tache(ajouter, fini=reussi)
