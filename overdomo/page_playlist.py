"""Onglet Playlist : où écouter « Ma playlist », sa copie sur YouTube Music, et ses titres."""

import webbrowser

import customtkinter as ctk

from . import dessin
from .importation import NOM, jours
from .ordinateur import PC

NOM_MAX = 150  # caractères, chez YouTube


def pluriel(n: int, mot: str) -> str:
    return f"{n} {mot}{'s' * (n > 1)}"


def nom_valable(texte: str) -> str:
    """Un nom tel que YouTube l'accepte ; vide s'il n'en reste rien."""
    return " ".join(texte.replace("<", "").replace(">", "").split())[:NOM_MAX]


class PagePlaylist(ctk.CTkFrame):
    """Suit l'état de fenetre deux fois par seconde ; seul ce qui a changé est redessiné."""

    def __init__(self, parent, fenetre):
        super().__init__(parent, fg_color="transparent")
        f = self.fenetre = fenetre
        self._vus = {}  # partie de la page : ce qu'elle montre

        cadre, p = f._panneau(self)
        cadre.pack(fill="x")
        ligne = f._ligne(p)
        self.b_titres = f._bouton(ligne, "Changer les titres", self._changer, width=160)
        self.b_titres.pack(side="right")
        self.l_titres, self.l_chanteurs = f._texte(ligne, gras=True, taille=16), f._texte(ligne, couleur=f.t.pale)
        self.l_titres.pack(side="left")
        self.l_chanteurs.pack(side="left", padx=(12, 0))
        self.c_lieux = f._ligne(p, pady=(10, 0))
        self.c_lecture = ctk.CTkFrame(p, fg_color="transparent")
        self.l_lecture = f._texte(self.c_lecture, couleur=f.t.titre)
        for texte, commande in (("Arrêter", self._arreter), ("Suivant", lambda: self._avancer(1)),
                                ("Précédent", lambda: self._avancer(-1))):
            f._bouton(self.c_lecture, texte, commande, width=84).pack(side="right", padx=(8, 0))
        self.l_lecture.pack(side="left")

        cadre, p = f._panneau(self)
        cadre.pack(fill="x", pady=(10, 0))
        ligne = f._ligne(p)
        self.b_compte = f._bouton(ligne, "Mon compte", lambda: f._ouvrir(("youtube",)), width=110)
        self.b_compte.pack(side="right")
        self.b_toutes = f._bouton(ligne, "Mes playlists", lambda: f._ouvrir(("bibliotheque", (), True)), width=120)
        f._texte(ligne, "Sur YouTube Music", gras=True, taille=16).pack(side="left")
        self.l_youtube = f._texte(ligne, couleur=f.t.pale)
        self.l_youtube.pack(side="left", padx=(12, 0))
        self.c_youtube = ctk.CTkFrame(p, fg_color="transparent")
        f._texte(self.c_youtube, "Nom", f.t.pale).pack(side="left", padx=(0, 10))
        self.b_envoyer = f._bouton(self.c_youtube, "Mettre à jour", self._envoyer, True, width=130)
        self.b_envoyer.pack(side="right", padx=(8, 0))
        self.b_voir = f._bouton(self.c_youtube, "Voir", self._voir, width=70)
        self.b_renommer = f._bouton(self.c_youtube, "Renommer", self._renommer, width=100)
        self.nom = f._entree(self.c_youtube, NOM)
        self.nom.bind("<Return>", lambda _: self._renommer())
        self.nom.pack(side="left", fill="x", expand=True)
        self._nom = ""  # celui de YouTube, tel qu'il est écrit dans le champ

        self.grille = dessin.Choix(self, f.t, self._agir)
        self.grille.pack(fill="both", expand=True, pady=(12, 0))
        if self._prete():
            f.preparer_playlist(lambda _: None)
        self._suivre()

    # --- Ce qui est affiché ---

    def _prete(self):
        return bool(self.fenetre.playlist or self.fenetre.favoris_de("Musique"))

    def _en_cours(self):
        """Où « Ma playlist » joue, ou None."""
        f = self.fenetre
        return f._enceinte if f._enceinte in f._playlists else next(iter(f._playlists), None)

    def _lieux(self):
        return {e["id"]: e["nom"] or "Enceinte" for e in self.fenetre._lieux() if e["pret"]}

    def _lieu(self, lieux):
        """Où part un titre cliqué : là où la playlist joue, sinon le dernier choix de l'onglet Son."""
        return next(i for i in (self._en_cours(), self.fenetre._enceinte, *lieux) if i in lieux)

    def _change(self, partie, valeur):
        change = partie not in self._vus or self._vus[partie] != valeur
        self._vus[partie] = valeur
        return change

    def _suivre(self):
        if self.winfo_exists():
            self._montrer_ecoute()
            self._montrer_youtube()
            self.after(400, self._suivre)

    def _montrer_ecoute(self):
        f, titres, lieux, ici = self.fenetre, self.fenetre.playlist or [], self._lieux(), self._en_cours()
        artistes = list(dict.fromkeys(t["artiste"] for t in titres))
        suite = f" et {len(artistes) - 4} autres" if len(artistes) > 5 else ""
        f._ecrire(self.l_titres, "Je prépare ta playlist…" if f.compose else pluriel(len(titres), "titre") if titres
                  else "Ta playlist est vide")
        f._ecrire(self.l_chanteurs, "" if f.compose else "de " + ", ".join(artistes[:4 if suite else 5]) + suite if titres
                  else "Donne une étoile à tes chanteurs : elle se remplira toute seule.")
        self.b_titres.configure(text="Changer les titres" if self._prete() else "Choisir des chanteurs",
                                state="disabled" if f.compose else "normal")
        if self._change("lieux", (tuple(lieux.items()), frozenset(f._playlists), bool(titres))):
            for enfant in self.c_lieux.winfo_children():
                enfant.destroy()
            if titres:
                f._texte(self.c_lieux, "Écouter sur", f.t.pale).grid(row=0, column=0, padx=(0, 10))
                for n, (ident, nom) in enumerate(lieux.items()):
                    f._bouton(self.c_lieux, nom if len(nom) <= 16 else nom[:15] + "…", lambda i=ident: self._ecouter(i),
                              ident in f._playlists, width=134, icone=dessin.PC if ident == PC else dessin.SON
                              ).grid(row=n // 4, column=1 + n % 4, padx=(0, 8), pady=(0, 6))
            else:
                self.c_lieux.configure(height=1)
        lecture = f._playlists.get(ici)
        f._montrer(self.c_lecture, bool(lecture), fill="x", pady=(4, 0))
        if lecture:
            t = lecture.titre
            texte = f"{lecture.rang + 1} / {len(lecture.titres)} : {t['nom']} de {t['artiste']}"
            f._ecrire(self.l_lecture, texte if len(texte) <= 62 else texte[:61] + "…")
        joue = lecture.titre if lecture else None
        lieu = lieux.get(self._lieu(lieux), "") if lieux else ""
        if self._change("titres", (titres, len(f.favoris), joue and annonce(joue), lieu)):
            self.grille.montrer([{
                "titre": f"Les titres : un clic lance la playlist à partir de là, sur {lieu}" if lieu else "Les titres",
                "aide": "", "cases": [
                    {"icone": dessin.HAUT_PARLEUR if t == joue else dessin.NOTE, "nom": t["nom"], "detail": t["artiste"],
                     "etoile": f.est_favori(t), "valeur": n} for n, t in enumerate(titres)]}] if titres else [], debut=False)

    def _montrer_youtube(self):
        f, envoi, compte = self.fenetre, self.fenetre.importation, self.fenetre.importation.compte
        connecte, en_ligne = compte.connecte(), bool(envoi.suivi["playlist"])
        avancement = envoi.avancement
        if not connecte:
            texte = "La connexion a expiré : reconnecte ton compte." if compte.enregistre() else "Pour l'avoir sur tous tes appareils."
        elif avancement:
            texte = (f"Mise à jour : {avancement[0]} sur {avancement[1]}. Laisse OverDomo ouvert." if avancement[1]
                     else "Je regarde ce qui a changé…")
        elif not en_ligne:
            texte = "Pas encore envoyée"
        else:
            texte = self._difference(envoi)
        f._ecrire(self.l_youtube, texte)
        f._ecrire(self.b_compte, "Mon compte" if connecte else "Connecter mon compte")
        f._montrer(self.b_toutes, connecte, side="right", padx=(0, 8), after=self.b_compte)
        f._montrer(self.c_youtube, connecte, fill="x", pady=(10, 0))
        for bouton in (self.b_voir, self.b_renommer):
            f._montrer(bouton, en_ligne, side="right", padx=(8, 0), before=self.nom)
            bouton.configure(state="disabled" if avancement else "normal")
        self.b_envoyer.configure(
            text="Arrêter" if avancement else "Mettre à jour" if en_ligne else "Envoyer",
            state="disabled" if not f.playlist or avancement and envoi.arret_demande else "normal")
        nom, ecrit = envoi.suivi["nom"], self.nom.get()
        if ecrit == nom:
            self._nom = nom
        elif nom != self._nom and ecrit == self._nom:  # sans effacer ce qui est en train d'être écrit
            self.nom.delete(0, "end")
            self.nom.insert(0, nom)
            self._nom = nom

    def _difference(self, envoi):
        ajouts, retraits, introuvables = envoi.bilan(self.fenetre.playlist or [])
        if not self.fenetre.playlist:
            return ""
        changements = len(ajouts) + len(retraits)
        texte = ", ".join(f"{len(l)} à {quoi}" for l, quoi in ((ajouts, "ajouter"), (retraits, "retirer")) if l)
        if changements and jours(changements) > 1:
            texte += f", en {jours(changements)} jours"
        return (f"Titres : {texte}" if texte else "À jour") + (f" ({pluriel(len(introuvables), 'introuvable')})" if introuvables else "")

    # --- Actions ---

    def _changer(self):
        f = self.fenetre
        if self._prete():
            return f.preparer_playlist(lambda _: f.dire("Voici d'autres titres de tes chanteurs."), autre=True)
        f._aller("Son")
        f._actualiser()
        for recherche in f._recherches:
            if "Musique" in recherche.onglets.cget("values"):
                recherche.choisir("Musique")

    def _ecouter(self, ident):
        f, ici = self.fenetre, self._en_cours()
        if ident in f._playlists:
            return f.dire("Ta playlist joue déjà ici.")
        if ici:
            return f._envoyer_playlist(ici, ident)
        f._choisir_enceinte(ident)
        f._enchainer(ident, f.playlist)

    def _agir(self, action, valeur):
        f = self.fenetre
        if action == "survol":
            f.dire(valeur or "")
        elif action == "etoile":
            f.basculer_favori(f.playlist[valeur])
        elif lieux := self._lieux():
            f._enchainer(self._lieu(lieux), f.playlist, valeur)

    def _avancer(self, pas):
        if ici := self._en_cours():
            self.fenetre._avancer(ici, pas)

    def _arreter(self):
        if ici := self._en_cours():
            del self.fenetre._playlists[ici]
            self.fenetre.tache(lambda: self.fenetre._piloter(ici, "stop"))

    def _voir(self):
        webbrowser.open(f"https://music.youtube.com/playlist?list={self.fenetre.importation.suivi['playlist']}")

    def _nouveau_nom(self):
        """Le nom écrit, s'il a été changé."""
        nom = nom_valable(self.nom.get())
        return nom if nom and nom != self.fenetre.importation.suivi["nom"] else None

    def _renommer(self):
        f, nom = self.fenetre, self._nouveau_nom()
        if not f.importation.suivi["playlist"] or f.importation.en_cours:
            return  # le nom partira avec la playlist
        if not nom:
            return f.dire("Écris le nouveau nom dans le champ, puis clique sur « Renommer ».")
        f.tache(lambda: f.importation.renommer(nom),
                fini=lambda _: f.dire(f"Ta playlist s'appelle maintenant « {nom} » sur YouTube Music."))

    def _envoyer(self):
        f, envoi, nom = self.fenetre, self.fenetre.importation, self._nouveau_nom()
        if envoi.en_cours:
            return envoi.arreter()
        titres = f.playlist

        def fini(complete):
            introuvables = envoi.bilan(titres)[2]
            f.dire("Mise à jour arrêtée. Un clic sur « Mettre à jour » la continuera." if not complete else
                   "Ta playlist est à jour sur YouTube Music."
                   + (f" Introuvable : {', '.join(introuvables[:3])}{'…' * (len(introuvables) > 3)}" if introuvables else ""))

        f.dire("Je mets ta playlist à jour sur YouTube Music…")
        f.tache(lambda: envoi.mettre_a_jour(titres, nom), fini=fini)


def annonce(titre: dict) -> str:
    return f"{titre['nom']} de {titre['artiste']}"
