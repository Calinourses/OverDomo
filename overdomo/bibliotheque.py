"""Toutes les playlists d'un compte YouTube Music : les créer, les modifier et les supprimer, une ou plusieurs à la fois.

Chaque changement passe par l'accès officiel de YouTube, et compte dans la même limite du jour que la copie de « Ma playlist ».
"""

import re

from . import OverDomoError
from .importation import PAR_JOUR, Importation, Refus, lire_fiche

ACCES = {"private": "Privée", "unlisted": "Non répertoriée", "public": "Publique"}
_LIEN = re.compile(r"(?:youtu\.be/|[?&]v=|/shorts/)([\w-]{11})(?![\w-])")
_EXPLICATIONS = {
    "playlistNotFound": "Cette playlist n'est plus dans ton compte YouTube Music.",
    "quotaExceeded": f"Limite de YouTube atteinte pour aujourd'hui : environ {PAR_JOUR} changements. Réessaie demain, après 9 h "
                     "du matin.",
    "manualSortRequired": "YouTube range cette playlist tout seul. Choisis l'ordre « Manuel » dans son menu de tri, sur "
                          "YouTube, puis recommence.",
    "maxPlaylistExceeded": "Ton compte a déjà le nombre maximal de playlists.",
    "playlistContainsMaximumNumberOfVideos": "Cette playlist est pleine.",
    "videoNotFound": "Ce titre n'est plus sur YouTube."}


class Bibliotheque:
    """listes et contenus gardent ce qui a été lu sur YouTube, et suivent chaque changement sans tout relire.

    Une playlist : id, nom, description, langue, acces (voir ACCES) et nombre de titres. Un titre : element (sa place dans la
    playlist), video, nom et artiste.
    """

    def __init__(self, envoi: Importation):
        self.envoi = envoi
        self.avancement = None  # (changements faits, prévus)
        self.oublier()

    def oublier(self) -> None:
        """Le compte a changé : ce qui a été lu n'est plus le sien."""
        self.listes, self.contenus = None, {}

    @property
    def occupee(self) -> bool:
        return self.avancement is not None or self.envoi.en_cours

    def trouver(self, ident: str) -> dict | None:
        return next((p for p in self.listes or () if p["id"] == ident), None)

    # --- Lire ---

    def lire(self) -> None:
        self.listes = [{
            "id": e["id"], "nom": e["snippet"]["title"], "description": e["snippet"].get("description", ""),
            "langue": e["snippet"].get("defaultLanguage"), "acces": e["status"]["privacyStatus"],
            "titres": e["contentDetails"]["itemCount"]}
            for e in self._pages("playlists", {"part": "snippet,status,contentDetails", "mine": "true"})]

    def lire_titres(self, ident: str) -> None:
        self.contenus[ident] = titres = [{
            "element": e["id"], "video": e["snippet"]["resourceId"]["videoId"], "nom": e["snippet"]["title"],
            "artiste": e["snippet"].get("videoOwnerChannelTitle", "").removesuffix(" - Topic")}
            for e in self._pages("playlistItems", {"part": "snippet", "playlistId": ident})]
        self._changer(ident, titres=len(titres))

    def chercher(self, texte: str) -> list[dict]:
        """Titres trouvés sur YouTube Music, sans toucher à la limite du jour ; ou celui dont le lien est donné."""
        if lien := _LIEN.search(texte):
            nom, chaine = lire_fiche(lien[1])
            return [{"id": lien[1], "titre": nom, "detail": chaine.removesuffix(" - Topic")}] if nom else []
        if self.envoi.en_cours:
            raise OverDomoError("OverDomo met « Ma playlist » à jour : cherche un titre quand ce sera fini.")
        return self.envoi.page.rechercher(texte)

    # --- Changer ---

    def creer(self, noms: list[str], description: str, acces: str) -> list[str]:
        """Identifiants des playlists créées, vides."""
        crees = []
        if self.listes is None:
            self.lire()

        def creer(nom):
            ident = self._demander("POST", "playlists", {"part": "snippet,status"}, {
                "snippet": {"title": nom, "description": description}, "status": {"privacyStatus": acces}})["id"]
            crees.append(ident)
            # Sans relire la liste : YouTube met quelques secondes à y montrer une playlist toute neuve.
            self.listes = [{"id": ident, "nom": nom, "description": description, "langue": None, "acces": acces, "titres": 0},
                           *self.listes]
            self.contenus[ident] = []

        self._un_par_un(creer, noms)
        return crees

    def modifier(self, ident: str, nom: str, description: str, acces: str) -> None:
        self._un_par_un(lambda _: self._modifier(ident, nom=nom, description=description, acces=acces), [ident])

    def partager(self, idents: list[str], acces: str) -> None:
        self._un_par_un(lambda ident: self._modifier(ident, acces=acces), [i for i in idents if self.trouver(i)["acces"] != acces])

    def supprimer(self, idents: list[str]) -> None:
        def supprimer(ident):
            try:
                self._demander("DELETE", "playlists", {"id": ident}, absente=True)
            except Refus as refus:
                if refus.raison != "playlistNotFound":  # sinon, elle l'est déjà
                    raise
            self.listes = [p for p in self.listes if p["id"] != ident]
            self.contenus.pop(ident, None)
            if ident == self.envoi.suivi["playlist"]:
                self.envoi.oublier()

        self._un_par_un(supprimer, idents)

    def ajouter(self, idents: list[str], piste: dict) -> None:
        """Ajoute un titre trouvé par chercher() à la fin de chaque playlist."""
        def ajouter(ident):
            self._demander("POST", "playlistItems", {"part": "snippet"}, {"snippet": {
                "playlistId": ident, "resourceId": {"kind": "youtube#video", "videoId": piste["id"]}}})
            self.contenus.pop(ident, None)
            self._changer(ident, titres=self.trouver(ident)["titres"] + 1)

        self._un_par_un(ajouter, idents)

    def retirer(self, ident: str, elements: list[str]) -> None:
        def retirer(element):
            try:
                self._demander("DELETE", "playlistItems", {"id": element})
            except Refus as refus:
                if refus.raison != "playlistItemNotFound":
                    raise
            self._ranger(ident, [t for t in self.contenus[ident] if t["element"] != element])

        self._un_par_un(retirer, elements)

    def placer(self, ident: str, elements: list[str], avant: str | None) -> None:
        """Range ces titres, dans leur ordre actuel, juste avant un autre ; à la fin sans lui."""
        def placer(titre):
            titres = self.contenus[ident]
            reste = [t for t in titres if t["element"] != titre["element"]]
            rang = next((n for n, t in enumerate(reste) if t["element"] == avant), len(reste))
            if titres.index(titre) != rang:
                self._demander("PUT", "playlistItems", {"part": "snippet"}, {"id": titre["element"], "snippet": {
                    "playlistId": ident, "position": rang, "resourceId": {"kind": "youtube#video", "videoId": titre["video"]}}})
                self._ranger(ident, [*reste[:rang], titre, *reste[rang:]])

        self._un_par_un(placer, [t for t in self.contenus[ident] if t["element"] in elements])

    # --- Une demande à la fois ---

    def _un_par_un(self, faire, elements):
        """Ce qui est fait reste fait : un refus arrête la suite, et dit où elle en était."""
        with self.envoi.seul():
            self.avancement = 0, len(elements)
            try:
                for n, element in enumerate(elements, 1):
                    faire(element)
                    self.avancement = n, len(elements)
            except OverDomoError as e:
                faits, prevus = self.avancement
                raise OverDomoError(f"Arrêté après {faits} sur {prevus}. {e}" if faits else str(e)) from e
            finally:
                self.avancement = None

    def _modifier(self, ident, **valeurs):
        p = {**self.trouver(ident), **valeurs}
        # YouTube efface ce qui n'est pas renvoyé avec le nom.
        self._demander("PUT", "playlists", {"part": "snippet,status"}, {
            "id": ident, "status": {"privacyStatus": p["acces"]}, "snippet": {
                "title": p["nom"], "description": p["description"], **({"defaultLanguage": p["langue"]} if p["langue"] else {})}})
        self._changer(ident, **valeurs)
        if ident == self.envoi.suivi["playlist"]:
            self.envoi.suivi["nom"] = p["nom"]
            self.envoi.garder()

    def _changer(self, ident, **valeurs):
        self.listes = [{**p, **valeurs} if p["id"] == ident else p for p in self.listes or ()]

    def _ranger(self, ident, titres):
        self.contenus[ident] = titres
        self._changer(ident, titres=len(titres))

    def _pages(self, quoi, parametres):
        elements, suite = [], {}
        while True:
            page = self._demander("GET", quoi, {**parametres, "maxResults": 50, **suite})
            elements += page["items"]
            if not page.get("nextPageToken"):
                return elements
            suite = {"pageToken": page["nextPageToken"]}

    def _demander(self, *demande, absente=False):
        """absente : ne pas expliquer qu'une playlist n'existe plus, l'appelant s'en charge."""
        try:
            return self.envoi.demander(*demande)
        except Refus as refus:
            if refus.raison not in _EXPLICATIONS or absente and refus.raison == "playlistNotFound":
                raise
            raise OverDomoError(_EXPLICATIONS[refus.raison]) from refus
