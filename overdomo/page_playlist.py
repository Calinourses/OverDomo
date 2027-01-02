"""Onglet Playlist : la liste des playlists, puis pour chacune ses chanteurs, ses titres et où l'écouter."""

import time
import webbrowser

import customtkinter as ctk

from . import OverDomoError, annuaires, dessin
from .collection import ACCES, jours
from .ordinateur import PC
from .recherche import ATTENTE

NOM_MAX = 150  # caractères, chez YouTube
CHANTEURS, TITRES, OPTIONS = ONGLETS = "Chanteurs", "Titres", "Options"
CODES = {texte: code for code, texte in ACCES.items()}


def pluriel(n: int, mot: str) -> str:
    return f"{n} {mot}{'s' * (n > 1)}"


def nom_valable(texte: str) -> str:
    """Un nom tel que YouTube l'accepte ; vide s'il n'en reste rien."""
    return " ".join(texte.replace("<", "").replace(">", "").split())[:NOM_MAX]


def resume(fiche: dict) -> str:
    """Nombre de titres et chanteurs."""
    titres = fiche["titres"]
    noms = [c["nom"] for c in fiche["chanteurs"]] or list(dict.fromkeys(t["artiste"] for t in titres))
    suite = f" et {len(noms) - 3} autres" if len(noms) > 4 else ""
    return " · ".join(filter(None, (pluriel(len(titres) if fiche["lue"] else fiche["nombre"], "titre"),
                                    ", ".join(noms[:3 if suite else 4]) + suite)))


def etat(collection, fiche: dict) -> str:
    """Où en est sa copie sur YouTube Music."""
    if collection.en_envoi is fiche:
        faits, prevus = collection.avancement or (0, 0)
        return f"Envoi : {faits} sur {prevus}" if prevus else "Je compare avec YouTube Music…"
    if fiche["envoi"]:
        return ("En attente : reconnecte ton compte" if not collection.compte.connecte() else "En attente" if collection.reprise < time.time()
                else "La suite partira toute seule " + ("dans quelques minutes" if collection.reprise - time.time() <= 300 else "demain après 9 h"))
    if not fiche["youtube"]:
        return "Pas encore sur YouTube Music"
    ajouts, retraits, _ = collection.bilan(fiche)
    texte = ", ".join(f"{len(liste)} à {quoi}" for liste, quoi in ((ajouts, "ajouter"), (retraits, "retirer")) if liste)
    n = collection.changements(fiche)
    if not n:
        return "À jour sur YouTube Music"
    return f"À envoyer : {texte or 'le nom ou l’accès'}" + (f", en {jours(n)} jours" if jours(n) > 1 else "")


class _Page(ctk.CTkFrame):
    """montrer() redessine ce qui a changé, deux fois par seconde."""

    def __init__(self, parent, fenetre):
        super().__init__(parent, fg_color="transparent")
        self.fenetre, self.collection = fenetre, fenetre.collection
        self._vus = {}  # partie de la page : ce qu'elle montre

    def _suivre(self):
        if self.winfo_exists():
            self.montrer()
            self.after(400, self._suivre)

    def _change(self, partie, valeur):
        change = partie not in self._vus or self._vus[partie] != valeur
        self._vus[partie] = valeur
        return change

    @staticmethod
    def _activer(element, oui):
        if (element.cget("state") == "normal") != bool(oui):
            element.configure(state="normal" if oui else "disabled")


class PageListes(_Page):
    """Toutes les playlists ; un clic en ouvre une."""

    def __init__(self, parent, fenetre):
        super().__init__(parent, fenetre)
        f = fenetre
        ligne = f._ligne(self, pady=(0, 10))
        f._bouton(ligne, "Nouvelle playlist", lambda: f._ouvrir(("playlist", None)), True, width=150, icone=dessin.PLUS).pack(side="left")
        self.b_compte = f._bouton(ligne, "Mon compte", lambda: f._ouvrir(("youtube",)), width=180)
        self.b_compte.pack(side="right")
        self.l_etat = f._texte(ligne, couleur=f.t.pale)
        self.l_etat.pack(side="left", padx=(14, 0))
        self.grille = dessin.Choix(self, f.t, self._agir)
        self.grille.pack(fill="both", expand=True)
        f.lire_playlists()
        self._suivre()

    def montrer(self):
        f, c = self.fenetre, self.collection
        connecte = c.compte.connecte()
        f._ecrire(self.b_compte, "Mon compte YouTube" if connecte else "Connecter YouTube Music")
        f._ecrire(self.l_etat, "Je lis ton compte YouTube Music…" if f.lecture_listes else "")
        jouees = {id(p.fiche) for p in f._playlists.values()}
        self.grille.montrer([{
            "titre": "Mes playlists", "aide": "Crée ta première playlist : choisis un nom et des chanteurs, OverDomo trouve les titres.",
            "cases": [{"icone": dessin.HAUT_PARLEUR if id(p) in jouees else dessin.LISTE, "survol": dessin.CRAYON, "nom": c.nom(p),
                       "detail": resume(p) if not connecte or c.en_envoi is not p and not p["envoi"] and not c.changements(p)
                       else etat(c, p), "fleche": True, "valeur": p["id"]} for p in c.fiches]}], debut=False)

    def _agir(self, action, ident):
        if action == "survol":
            return self.fenetre.dire(ident or "")
        self.fenetre._ouvrir(("playlist", ident))


class PagePlaylist(_Page):
    """Une playlist. Tout changement est gardé aussitôt ; « Envoyer » le porte sur YouTube Music."""

    def __init__(self, parent, fenetre, ident=None):
        super().__init__(parent, fenetre)
        f = fenetre
        self.fiche = self.collection.trouver(ident) or self.collection.nouvelle()
        self._proches, self._etudies = None, None  # artistes proposés, et pour quels chanteurs
        self._texte, self._trouves, self._attente = "", None, None  # recherche en cours

        ligne = f._ligne(self, pady=(0, 8))
        f._bouton(ligne, "‹  Retour", lambda: f._ouvrir(None), width=100).pack(side="left", padx=(0, 10))
        self.b_envoyer = f._bouton(ligne, "Envoyer", self._envoyer, True, width=180, icone=dessin.ENVOI)
        self.b_envoyer.pack(side="right", padx=(10, 0))
        self.nom = f._entree(ligne, "Nom de la playlist")
        self._nom = self.fiche["nom"]
        if self._nom:
            self.nom.insert(0, self._nom)
        self.nom.bind("<KeyRelease>", lambda _: self._nommer())
        self.nom.bind("<Return>", lambda _: self.focus_set())
        self.nom.pack(side="left", fill="x", expand=True)
        ligne = f._ligne(self, pady=(0, 8))
        self.l_resume, self.l_etat = f._texte(ligne), f._texte(ligne, couleur=f.t.pale)
        self.l_resume.pack(side="left")
        self.l_etat.pack(side="right")

        cadre, p = f._panneau(self)
        p.pack_configure(pady=10)
        cadre.pack(fill="x")
        self.c_lieux, self.inters = f._ligne(p), {}
        self.c_lecture = ctk.CTkFrame(p, fg_color="transparent")
        self.l_lecture = f._texte(self.c_lecture, couleur=f.t.titre)
        for texte, pas in (("Suivant", 1), ("Précédent", -1)):
            f._bouton(self.c_lecture, texte, lambda n=pas: self._avancer(n), width=84).pack(side="right", padx=(8, 0))
        self.l_lecture.pack(side="left")
        self.l_plusieurs = f._texte(p, "YouTube Music Premium ne joue que sur un appareil à la fois par compte. Pour plusieurs "
                                    "enceintes ensemble, crée un groupe dans Google Home : il apparaîtra ici.", f.t.pale, taille=12)
        self.l_plusieurs.configure(justify="left", wraplength=690)

        ligne = f._ligne(self, pady=(10, 6))
        self.onglets = f._onglets(ligne, list(ONGLETS), self.choisir, 300)
        self.onglets.pack(side="left", padx=(0, 8))
        self.b_autres = f._bouton(ligne, "D'autres titres", self._autres, width=130)
        self.champ = f._entree(ligne)
        self.champ.bind("<KeyRelease>", lambda _: self._saisie())
        self.champ.bind("<Return>", lambda _: self._premier())
        self.champ.bind("<Escape>", lambda _: self._effacer())
        self.grille = dessin.Choix(self, f.t, self._agir)
        self.options = self._creer_options()
        self.choisir(CHANTEURS if self.fiche["chanteurs"] or not self.fiche["titres"] and self.fiche["lue"] else TITRES)
        if self.fiche["youtube"] and self.collection.compte.connecte():
            f.tache(lambda: self.collection.relire(self.fiche))
        if ident is None:
            self.after(50, lambda: self.winfo_exists() and self.nom.focus_set())
        self._suivre()

    def destroy(self):
        self.collection.garder()  # le nom écrit
        super().destroy()

    def _creer_options(self):
        f = self.fenetre
        cadre, p = f._panneau(self)
        ligne = f._ligne(p, pady=(0, 2))
        f._texte(ligne, "Qui peut l'écouter").pack(side="left", padx=(0, 16))
        self.acces = f._onglets(ligne, list(CODES), self._partager, 330)
        self.acces.pack(side="left")
        f._texte(p, "Privée : toi seul. Avec le lien : ceux à qui tu l'envoies. Publique : tout le monde.", f.t.pale, taille=12
                 ).pack(anchor="w", pady=(0, 14))
        ligne = f._ligne(p)
        self.b_voir = f._bouton(ligne, "Voir sur YouTube Music", self._voir, width=190)
        self.b_voir.pack(side="left")
        self.b_supprimer = f._bouton(ligne, "Supprimer la playlist…", self._supprimer, width=180)
        self.b_supprimer.pack(side="right")
        return cadre

    # --- Ce qui est affiché ---

    def choisir(self, onglet):
        f = self.fenetre
        self.onglet = onglet
        self.onglets.set(onglet)
        self._effacer()
        for element in (self.b_autres, self.champ, self.grille, self.options):
            element.pack_forget()
        if onglet == OPTIONS:
            self.options.pack(fill="x")
        else:
            if onglet == TITRES:
                self.b_autres.pack(side="right", padx=(8, 0))
            self.champ.configure(placeholder_text="Chercher un chanteur…" if onglet == CHANTEURS else "Ajouter un titre…")
            self.champ.pack(side="left", fill="x", expand=True)
            self.grille.pack(fill="both", expand=True)
        self._montrer_grille()

    def montrer(self):
        f, c, p = self.fenetre, self.collection, self.fiche
        self._montrer_nom()
        remplie = c.en_composition is p
        f._ecrire(self.l_resume, "Je choisis les titres…" if remplie else "Je lis ses titres…" if not p["lue"]
                  else resume(p) if p["titres"] or p["chanteurs"] else "Donne-lui un nom, puis coche des chanteurs.")
        connecte = c.compte.connecte()
        f._ecrire(self.l_etat, etat(c, p) if connecte or p["envoi"] else "")
        envoi = p["envoi"] or c.en_envoi is p
        f._ecrire(self.b_envoyer, "Arrêter l'envoi" if envoi else "Envoyer" if connecte else "Connecter YouTube")
        self._activer(self.b_envoyer, p["envoi"] or not connecte or not envoi and not remplie and (p["titres"] or p["youtube"]) and c.changements(p))
        self._activer(self.b_autres, p["chanteurs"] and not remplie)
        self._activer(self.b_voir, p["youtube"])
        self._activer(self.b_supprimer, not envoi and not remplie and c.trouver(p["id"]))
        if self.acces.get() != ACCES.get(p["acces"]):
            self.acces.set(ACCES.get(p["acces"], ""))
        self._montrer_ecoute()
        if self.onglet == CHANTEURS:
            self._proposer()
        self._montrer_grille()

    def _montrer_nom(self):
        """Un nom changé sur YouTube remplace celui du champ, sans effacer ce qui est en train d'être écrit."""
        nom = self.fiche["nom"]
        if nom != self._nom:
            self.nom.delete(0, "end")
            self.nom.insert(0, nom)
            self._nom = nom

    def _ici(self):
        """Les endroits où cette playlist joue."""
        return [i for i, p in self.fenetre._playlists.items() if p.fiche is self.fiche]

    def _montrer_ecoute(self):
        f, ici = self.fenetre, self._ici()
        lieux = {e["id"]: e["nom"] or "Enceinte" for e in f._lieux() if e["pret"]}
        if self._change("lieux", tuple(lieux.items())):
            for enfant in self.c_lieux.winfo_children():
                enfant.destroy()
            f._texte(self.c_lieux, "Écouter sur", f.t.pale).grid(row=0, column=0, padx=(0, 14))
            self.inters, colonnes = {}, 4 if max(map(len, lieux.values()), default=0) <= 10 else 3
            for n, (ident, nom) in enumerate(lieux.items()):
                case = ctk.CTkFrame(self.c_lieux, fg_color="transparent")
                case.grid(row=n // colonnes, column=1 + n % colonnes, sticky="w", padx=(0, 22), pady=3)
                inter = self.inters[ident] = dessin.Interrupteur(case, f.t, lambda i=ident: self._basculer(i), 24)
                inter.pack(side="left", padx=(0, 8))
                f._texte(case, nom if len(nom) <= 16 else nom[:15] + "…").pack(side="left")
        for ident, inter in self.inters.items():
            inter.montrer(ident in ici)
        f._montrer(self.c_lecture, bool(ici), fill="x", pady=(8, 0))
        f._montrer(self.l_plusieurs, len(ici) > 1, fill="x", pady=(4, 0))
        if ici:
            lecture = f._playlists[ici[0]]
            texte = f"{lecture.rang + 1} / {len(lecture.titres)} : {lecture.titre['nom']} de {lecture.titre['artiste']}"
            f._ecrire(self.l_lecture, texte if len(texte) <= 62 else texte[:61] + "…")

    def _montrer_grille(self):
        if self.onglet != OPTIONS:
            self.grille.montrer(self._resultats() if self._texte else self._chanteurs() if self.onglet == CHANTEURS else self._titres(),
                                debut=self._change("grille", (self.onglet, self._texte)))

    def _case_chanteur(self, artiste, detail):
        presents = {c["id"] for c in self.fiche["chanteurs"]}
        return {"icone": dessin.ARTISTE, "nom": artiste["nom"], "detail": detail, "coche": artiste["id"] in presents, "valeur": artiste}

    def _chanteurs(self):
        p, f = self.fiche, self.fenetre
        presents = {c["id"] for c in p["chanteurs"]}
        proposes = [self._case_chanteur(a, annuaires.detail(a)) for a in self._proches or () if a["id"] not in presents]
        attente = "Je cherche…" if self._proches is None else "Pas de proposition pour l'instant : cherche un chanteur au-dessus."
        if not presents and not p["titres"]:
            return [{"titre": "Coche tes premiers chanteurs, ou cherche-les au-dessus", "cases": proposes, "aide": attente}]
        return [{"titre": f"Ses chanteurs ({len(presents)})" if presents else "Ses chanteurs",
                 "aide": "Coche un chanteur ci-dessous, ou cherche-le : ses titres s'ajouteront à la playlist.",
                 "cases": [self._case_chanteur(c, pluriel(sum(t["artiste_id"] == c["id"] for t in p["titres"]), "titre"))
                           for c in p["chanteurs"]]},
                {"titre": f"Proches de « {f.collection.nom(p)} »", "cases": proposes, "aide": attente}]

    def _titres(self):
        p, f = self.fiche, self.fenetre
        joues = {id(f._playlists[i].titre) for i in self._ici()}
        introuvables = {id(t) for t in self.collection.bilan(p)[2]}
        lieu = next((nom for i, nom in self._vus.get("lieux", ()) if i == self._lieu()), "")
        return [{"titre": f"Un clic lance la playlist à partir d'un titre, sur {lieu}" if p["titres"] and lieu else "Ses titres",
                 "aide": "Aucun titre pour l'instant : coche des chanteurs, ou cherche un titre au-dessus." if p["lue"] else "Je lis ses titres…",
                 "cases": [{"icone": dessin.HAUT_PARLEUR if id(t) in joues else dessin.NOTE, "nom": t["nom"], "croix": True, "valeur": t,
                            "detail": t["artiste"] + " · introuvable sur YouTube Music" * (id(t) in introuvables)} for t in p["titres"]]}]

    def _resultats(self):
        genre = "artiste" if self.onglet == CHANTEURS else "titre"
        trouves = [c for c in self._trouves if c["type"] == genre] if isinstance(self._trouves, list) else []
        aide = ("Continue à écrire…" if len(self._texte) < 2 else "Je cherche…" if self._trouves is None
                else str(self._trouves) if isinstance(self._trouves, OverDomoError) else "Rien trouvé.")
        la = set(map(annuaires.chanson, self.fiche["titres"]))
        return [{"titre": "Résultats : coche un chanteur" if genre == "artiste" else "Résultats : un clic ajoute le titre", "aide": aide,
                 "cases": [self._case_chanteur(c, "Artiste") if genre == "artiste" else
                           {"icone": dessin.COCHE if annuaires.chanson(c) in la else dessin.NOTE, "survol": dessin.PLUS, "nom": c["nom"],
                            "detail": c["artiste"], "valeur": c} for c in trouves]}]

    # --- Chercher et proposer ---

    def _effacer(self):
        if self.champ.get():
            self.champ.delete(0, "end")
        self._saisie()

    def _saisie(self):
        texte = " ".join(self.champ.get().split())
        if texte == self._texte:
            return
        self._texte, self._trouves = texte, None
        if self._attente:
            self.after_cancel(self._attente)
        self._attente = self.after(ATTENTE, self._interroger) if len(texte) > 1 else None
        self._montrer_grille()

    def _interroger(self):
        self._attente, texte = None, self._texte

        def chercher():
            try:
                return annuaires.chercher_annuaire("Musique", texte)
            except OverDomoError as e:
                return e

        def recu(resultat):
            if self.winfo_exists() and texte == self._texte:
                self._trouves = resultat
                self._montrer_grille()

        self.fenetre.tache(chercher, fini=recu)

    def _premier(self):
        cases = self._resultats()[0]["cases"] if self._texte else ()
        if cases:
            self._agir("lancer", cases[0]["valeur"])

    def _proposer(self):
        """Artistes proches de la playlist ; tant qu'elle est vide, les favoris et ce qui leur ressemble."""
        p, favoris = self.fiche, self.fenetre.favoris_de("Musique")
        etudies = tuple(c["id"] for c in p["chanteurs"]) or (p["lue"] and bool(p["titres"]),)
        if etudies == self._etudies:
            return
        self._etudies, chanteurs, titres = etudies, p["chanteurs"], p["titres"]

        def chercher():
            try:
                if chanteurs or titres:
                    return annuaires.proches(chanteurs, titres)
                return [{**f, "raison": "Dans tes favoris"} for f in reversed(favoris) if f["type"] == "artiste"
                        ] + annuaires.propositions("Musique", favoris)
            except OverDomoError:
                return []

        def recus(proches):
            if self._etudies == etudies:
                self._proches = proches

        self.fenetre.tache(chercher, fini=recus)

    # --- Modifier ---

    def _agir(self, action, valeur):
        f, c = self.fenetre, self.collection
        if action == "survol":
            f.dire(valeur or "")
        elif valeur.get("type") != "titre":
            self._basculer_chanteur(valeur)
        elif action == "retirer":
            c.retirer(self.fiche, valeur)
            f.dire(f"« {valeur['nom']} » est retiré.")
        elif not self._texte:
            if lieu := self._lieu():
                rang = next(n for n, t in enumerate(self.fiche["titres"]) if t is valeur)
                for ident in self._ici() or [lieu]:
                    f.jouer_playlist(ident, self.fiche, rang)
        elif annuaires.chanson(valeur) in map(annuaires.chanson, self.fiche["titres"]):
            f.dire("Ce titre est déjà dans la playlist.")
        elif len(self.fiche["titres"]) >= annuaires.TITRES:
            f.dire(f"La playlist est pleine : {annuaires.TITRES} titres au plus. Retire-en un d'abord.", erreur=True)
        else:
            c.ajouter(self.fiche, valeur)
            f.dire(f"« {valeur['nom']} » est ajouté.")
        self._montrer_grille()

    def _basculer_chanteur(self, artiste):
        f, p = self.fenetre, self.fiche
        ajout = self.collection.basculer_chanteur(p, artiste)
        self._effacer()

        def rempli(_):
            n = sum(t["artiste_id"] == artiste["id"] for t in p["titres"])
            f.dire(f"{artiste['nom']} est retiré." if not ajout else f"{artiste['nom']} est ajouté : {pluriel(n, 'titre')}." if n
                   else f"Aucun titre trouvé pour {artiste['nom']}." if len(p["titres"]) < annuaires.TITRES
                   else "La playlist est pleine : retire des titres pour lui faire de la place.")

        f.dire("Je choisis les titres…")
        f.tache(lambda: self.collection.composer(p), fini=rempli)

    def _autres(self):
        f, p = self.fenetre, self.fiche
        if f._question("D'autres titres", "Remplacer les titres de tes chanteurs par d'autres ? Ceux que tu as ajoutés un par un restent.",
                       "Remplacer"):
            f.tache(lambda: self.collection.composer(p, autres=True), fini=lambda _: f.dire("Voici d'autres titres de tes chanteurs."))

    def _nommer(self):
        self.fiche["nom"] = self._nom = nom_valable(self.nom.get())

    def _partager(self, texte):
        self.fiche["acces"] = CODES[texte]
        self.collection.garder()

    # --- YouTube Music ---

    def _envoyer(self):
        f, c, p = self.fenetre, self.collection, self.fiche
        if p["envoi"]:
            c.arreter(p)
            return f.dire("Envoi arrêté. « Envoyer » le reprendra où il en était.")
        if not c.compte.connecte():
            return f._ouvrir(("youtube", ("playlist", p["id"])))
        c.demander_envoi(p)
        f.dire("J'envoie la playlist sur YouTube Music. Laisse OverDomo ouvert.")
        self.montrer()

    def _voir(self):
        webbrowser.open(f"https://music.youtube.com/playlist?list={self.fiche['youtube']}")

    def _supprimer(self):
        f, p, nom = self.fenetre, self.fiche, self.collection.nom(self.fiche)
        if not f._question("Supprimer la playlist", f"Supprimer « {nom} » ({pluriel(len(p['titres']), 'titre')}) "
                           + ("d'OverDomo et de YouTube Music ?" if p["youtube"] else "d'OverDomo ?")
                           + "\n\nC'est définitif : elle ne pourra pas être récupérée.", "Supprimer"):
            return

        def supprimee(_):
            f.dire(f"« {nom} » est supprimée.")
            if self.winfo_exists():
                f._ouvrir(None)

        f.tache(lambda: self.collection.supprimer(p), self.b_supprimer, supprimee)

    # --- Écouter ---

    def _lieu(self):
        """Où part un titre cliqué : là où la playlist joue, sinon le dernier choix de l'onglet Son."""
        lieux = [i for i, _ in self._vus.get("lieux", ())]
        return next((i for i in (*self._ici(), self.fenetre._enceinte, *lieux) if i in lieux), None)

    def _basculer(self, ident):
        """Lance la playlist ici, au titre qui joue déjà ailleurs ; ou l'arrête ici."""
        f, ici = self.fenetre, self._ici()
        if ident in ici:
            del f._playlists[ident]
            f.tache(lambda: f._piloter(ident, "stop"))
        elif self.fiche["lue"] and not self.fiche["titres"]:
            f.dire("Ta playlist est vide : coche d'abord des chanteurs.", erreur=True)
        else:
            f.jouer_playlist(ident, self.fiche, f._playlists[ici[0]].rang if ici else 0)
        self._montrer_ecoute()

    def _avancer(self, pas):
        """Le même titre partout où la playlist joue."""
        f, ici = self.fenetre, self._ici()
        rang = f._playlists[ici[0]].rang if ici else 0
        for ident in ici:
            f._playlists[ident].rang = rang
            f._avancer(ident, pas)
