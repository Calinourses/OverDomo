"""Garde une playlist d'un compte YouTube Music identique à « Ma playlist ».

La page cachée de YouTube Music trouve les titres ; l'accès officiel de YouTube (YouTube Data API) tient la playlist à jour.
"""

import contextlib
import json
import math
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import requests

from . import OverDomoError, annuaires, config
from .compte import EXPIRE, Compte
from .youtube import YouTube

DROITS = ["https://www.googleapis.com/auth/youtube"]
API = "https://www.googleapis.com/youtube/v3/"
FICHE = "https://www.youtube.com/oembed"  # nom et chaîne d'une vidéo : public, hors de la limite du jour
NOM = "Ma playlist OverDomo"
PAR_JOUR = 199  # changements acceptés par YouTube : 10 000 points par jour, 50 par changement
ESSAIS = 4  # YouTube refuse parfois un ajout qui suit le précédent de trop près
REFUS = 3  # titres refusés à la suite : le problème ne vient plus des titres
_EXPLICATIONS = {
    "accessNotConfigured": "YouTube n'est pas encore activé dans ton projet Google. Clique sur « Mon compte », puis sur « Activer "
                           "YouTube », attends quelques minutes, puis recommence.",
    "youtubeSignupRequired": "Ce compte n'a pas de chaîne YouTube, et Google en demande une pour créer une playlist. "
                             "Crée-la sur youtube.com, puis recommence.",
    "playlistNotFound": "Cette playlist n'est plus dans ton compte YouTube Music. Clique sur « Envoyer » pour la recréer.",
    "quotaExceeded": f"Limite de YouTube atteinte pour aujourd'hui : environ {PAR_JOUR} changements. Réessaie demain, "
                     "après 9 h du matin : la mise à jour reprendra où elle en est."}


class _Refus(OverDomoError):
    def __init__(self, raison, code):
        super().__init__(_EXPLICATIONS.get(raison, f"YouTube a refusé la demande ({raison})."))
        self.raison, self.titre = raison, code in (400, 404) and raison not in _EXPLICATIONS


def _cle(titre: dict) -> str:
    return f"{titre['nom']} de {titre['artiste']}"


def _lire_fiche(video: str) -> tuple[str, str]:
    """(nom, chaîne) d'une vidéo ; vides si elle n'est plus publique."""
    try:
        r = requests.get(FICHE, params={"url": f"https://www.youtube.com/watch?v={video}", "format": "json"}, timeout=20)
        return (r.json()["title"], r.json()["author_name"]) if r.ok else ("", "")
    except (requests.RequestException, ValueError, KeyError) as e:
        raise OverDomoError("YouTube ne répond pas pour l'instant : je ne peux pas relire ta playlist.") from e


def jours(changements: int) -> int:
    return math.ceil(changements / PAR_JOUR)


class Importation:
    """Une mise à jour à la fois. Chaque changement est noté sur le disque : interrompue, elle reprend où elle en était.

    suivi : nom et identifiant de la playlist, ids (vidéo de chaque titre déjà cherché, None s'il est introuvable) et mis
    (vidéos ajoutées par OverDomo : il ne retire jamais les autres, et ne remet pas celles que l'utilisateur a retirées).
    """

    def __init__(self, compte: Compte, page: YouTube):
        self.compte, self.page = compte, page
        self._occupe, self._arret, self._refuses = threading.Lock(), threading.Event(), 0
        self.avancement = None  # (changements faits, prévus) pendant une mise à jour
        self._fichier = config.DOSSIER / "import.json"
        try:
            lu = json.loads(self._fichier.read_text("utf-8"))
        except (OSError, ValueError):
            lu = {}
        self.suivi = {"nom": lu.get("nom") or NOM, "playlist": lu.get("playlist"), "ids": lu.get("ids", {}),
                      "mis": lu.get("mis", lu.get("ajoutes", []))}
        # La version 2026.12.30.115 ne gardait pas les titres envoyés : ils se relisent sur YouTube.
        self.a_retrouver = bool(lu.get("ajoutes") and lu.get("playlist"))
        self._reste = lu.get("reste", [])

    @property
    def en_cours(self) -> bool:
        return self.avancement is not None

    @property
    def arret_demande(self) -> bool:
        return self._arret.is_set()

    def arreter(self) -> None:
        self._arret.set()
        self.page.arreter()

    def garder(self) -> None:
        config.ecrire(self._fichier, json.dumps(self.suivi, ensure_ascii=False))

    def bilan(self, titres: list[dict]) -> tuple[list, list, list]:
        """Titres à ajouter, vidéos à retirer et titres introuvables, pour que la playlist de YouTube suive celle-ci."""
        ids, mis = self.suivi["ids"], set(self.suivi["mis"])
        ajouts, introuvables, voulus = [], [], set()
        for t in titres:
            video = ids.get(_cle(t), "")
            voulus.add(video)
            if video is None:
                introuvables.append(_cle(t))
            elif video not in mis:
                ajouts.append(t)
        return ajouts, [v for v in self.suivi["mis"] if v not in voulus], introuvables

    def retrouver(self, favoris: list[dict]) -> list[dict]:
        """Titres de la playlist envoyée par la version 2026.12.30.115 ; garder() les retient ensuite."""
        videos = self.suivi["mis"]
        with ThreadPoolExecutor(8) as fils:
            lus = [*fils.map(_lire_fiche, videos), *((t["nom"], t["artiste"]) for t in self._reste)]
        titres = annuaires.retrouver(favoris, lus)
        self.suivi["ids"] |= {_cle(t): video for t, video in zip(titres, videos) if t}
        self.a_retrouver = False
        return annuaires.uniques([t for t in titres if t])

    def renommer(self, nom: str) -> None:
        with self._seul():
            fiche = self._fiche()
            if not fiche:
                raise _Refus("playlistNotFound", 404)
            self._nommer(nom, fiche)

    def mettre_a_jour(self, titres: list[dict], nom: str | None = None) -> bool:
        """Crée la playlist, ou y ajoute et en retire ce qui a changé ; faux après arreter(). Un nom donné remplace l'actuel."""
        with self._seul():
            self._arret.clear()
            self._refuses, self.avancement = 0, (0, 0)
            try:
                self.compte.entete()  # inutile de chercher les titres si le compte est à reconnecter
                fiche = self._fiche() if self.suivi["playlist"] else None
                if fiche:
                    self.suivi["nom"] = fiche["title"]  # peut-être changé sur YouTube
                if nom and nom != self.suivi["nom"]:
                    self._nommer(nom, fiche)
                ajouts, retraits, _ = self.bilan(titres)
                self.avancement = 0, len(ajouts) + len(retraits)
                # Les ajouts d'abord : la playlist n'est jamais vide si la limite du jour coupe la mise à jour en deux.
                for faire, liste in ((self._ajouter, ajouts), (self._retirer, retraits)):
                    contexte = self._par_video() if liste and faire == self._retirer else None
                    for element in liste:
                        if self._arret.is_set() or faire(element, contexte) is False:
                            return False
                        self.garder()
                        self.avancement = self.avancement[0] + 1, self.avancement[1]
                self.garder()
                return True
            finally:
                self.avancement = None
                self.page.liberer()

    # --- Un changement à la fois ---

    @contextlib.contextmanager
    def _seul(self):
        if not self._occupe.acquire(blocking=False):
            raise OverDomoError("Une mise à jour sur YouTube Music est déjà en cours.")
        try:
            yield
        finally:
            self._occupe.release()

    def _ajouter(self, titre, _):
        s, cle = self.suivi, _cle(titre)
        if cle not in s["ids"]:
            video = self.page.trouver(titre["nom"], titre["artiste"])
            if self._arret.is_set():
                return False
            s["ids"][cle] = video
        video = s["ids"][cle]
        if not video or video in s["mis"]:
            return True
        try:
            self._inserer(video)
            s["mis"].append(video)
            self._refuses = 0
        except _Refus as refus:
            self._refuses += 1
            if not refus.titre or self._refuses == REFUS:
                raise
            s["ids"][cle] = None  # ce titre seul est refusé : la suite continue sans lui
        return True

    def _inserer(self, video):
        s = self.suivi
        if not s["playlist"]:
            s["playlist"] = self._demander("POST", "playlists", {"part": "snippet,status"}, {
                "snippet": {"title": s["nom"], "description": "Mes chanteurs favoris, choisis par OverDomo."},
                "status": {"privacyStatus": "private"}})["id"]
            self.garder()
        try:
            self._demander("POST", "playlistItems", {"part": "snippet"}, {"snippet": {
                "playlistId": s["playlist"], "resourceId": {"kind": "youtube#video", "videoId": video}}})
        except _Refus as refus:
            if refus.raison == "videoAlreadyInPlaylist":  # la réponse au premier essai s'était perdue
                return
            if refus.raison == "playlistNotFound":
                self._oublier()
            raise

    def _retirer(self, video, elements):
        for ident in elements.get(video, ()):
            try:
                self._demander("DELETE", "playlistItems", {"id": ident})
            except _Refus as refus:
                if refus.raison != "playlistItemNotFound":
                    raise
        self.suivi["mis"].remove(video)
        return True

    # --- La playlist sur YouTube ---

    def _oublier(self):
        self.suivi |= {"playlist": None, "mis": []}
        self.garder()

    def _fiche(self):
        """Nom et description actuels ; rien si la playlist a été supprimée, et une nouvelle prendra sa place."""
        for essai in range(2):  # une playlist toute neuve reste introuvable quelques secondes
            if fiches := self._demander("GET", "playlists", {"part": "snippet", "id": self.suivi["playlist"]})["items"]:
                return fiches[0]["snippet"]
            if not essai:
                time.sleep(3)
        self._oublier()
        return None

    def _nommer(self, nom, fiche):
        if fiche:  # YouTube efface ce qui n'est pas renvoyé avec le nom
            self._demander("PUT", "playlists", {"part": "snippet"}, {"id": self.suivi["playlist"], "snippet": {
                **{k: fiche[k] for k in ("description", "defaultLanguage") if fiche.get(k)}, "title": nom}})
        self.suivi["nom"] = nom
        self.garder()

    def _lire(self):
        """(identifiant dans la playlist, titre) de chaque élément."""
        lus, suite = [], {}
        while True:
            page = self._demander("GET", "playlistItems", {
                "part": "snippet", "playlistId": self.suivi["playlist"], "maxResults": 50, **suite})
            lus += [(e["id"], e["snippet"]) for e in page["items"]]
            if not page.get("nextPageToken"):
                return lus
            suite = {"pageToken": page["nextPageToken"]}

    def _par_video(self):
        elements = {}
        for ident, e in self._lire():
            elements.setdefault(e["resourceId"]["videoId"], []).append(ident)
        return elements

    def _demander(self, methode, quoi, parametres, contenu=None):
        for essai in range(ESSAIS):
            try:
                r = requests.request(methode, API + quoi, params=parametres, json=contenu, headers=self.compte.entete(), timeout=20)
            except requests.RequestException as e:
                raise OverDomoError("YouTube ne répond pas pour l'instant. Réessaie un peu plus tard.") from e
            if r.ok:
                return r.json() if r.content else {}
            try:
                raison = r.json()["error"]["errors"][0]["reason"]
            except (ValueError, LookupError, TypeError):
                raison = f"erreur {r.status_code}"
            if r.status_code == 401 and raison != "youtubeSignupRequired":
                self.compte.expire = True
                raise OverDomoError(EXPIRE)
            passager = raison in ("rateLimitExceeded", "playlistNotFound") or r.status_code >= 500 or (
                r.status_code == 409 and raison != "videoAlreadyInPlaylist")
            if not passager or essai == ESSAIS - 1:
                raise _Refus(raison, r.status_code)
            time.sleep(2 ** essai)
