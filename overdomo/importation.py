"""Copie une playlist dans un compte YouTube Music.

La page cachée de YouTube Music trouve les titres ; l'accès officiel de YouTube (YouTube Data API) crée la playlist.
"""

import json
import threading
import time

import requests

from . import OverDomoError, config
from .compte import EXPIRE, Compte
from .youtube import YouTube

DROITS = ["https://www.googleapis.com/auth/youtube"]
API = "https://www.googleapis.com/youtube/v3/"
ESSAIS = 4  # YouTube refuse parfois un ajout qui suit le précédent de trop près
REFUS = 3  # titres refusés à la suite : le problème ne vient plus des titres
_EXPLICATIONS = {
    "accessNotConfigured": "YouTube n'est pas encore activé dans ton projet Google. Clique sur « Activer YouTube », "
                           "attends une minute, puis recommence.",
    "youtubeSignupRequired": "Ce compte n'a pas de chaîne YouTube, et Google en demande une pour créer une playlist. "
                             "Crée-la sur youtube.com, puis recommence.",
    "playlistNotFound": "Cette playlist n'est plus dans ton compte YouTube Music. Si tu continues l'envoi, la suite ira dans une "
                        "nouvelle.",
    "quotaExceeded": "Limite de YouTube atteinte pour aujourd'hui : environ 199 titres. Continue l'envoi demain, "
                     "après 9 h du matin."}


class _Refus(OverDomoError):
    def __init__(self, raison, code):
        super().__init__(_EXPLICATIONS.get(raison, f"YouTube a refusé la demande ({raison})."))
        self.raison, self.titre = raison, code in (400, 404) and raison not in _EXPLICATIONS


class Importation:
    """Un envoi à la fois. Son avancement est gardé sur le disque : interrompu, il reprend où il en était."""

    def __init__(self, compte: Compte, page: YouTube):
        self.compte, self.page = compte, page
        self._envoi, self._arret, self._refuses = threading.Lock(), threading.Event(), 0
        self._fichier = config.DOSSIER / "import.json"
        try:
            self.suivi = json.loads(self._fichier.read_text("utf-8"))
        except (OSError, ValueError):
            self.suivi = {"nom": "", "playlist": None, "total": 0, "reste": [], "ajoutes": [], "introuvables": []}

    @property
    def en_cours(self) -> bool:
        return self._envoi.locked()

    def envoyer(self, titres: list[dict] | None = None) -> bool:
        """Envoie ces titres dans une nouvelle playlist, ou continue l'envoi interrompu ; faux après arreter()."""
        if not self._envoi.acquire(blocking=False):
            raise OverDomoError("Un envoi vers YouTube Music est déjà en cours.")
        self._arret.clear()
        self._refuses = 0
        try:
            self.compte.entete()  # inutile de chercher les titres si le compte est à reconnecter
            if titres:
                self.suivi = {"nom": f"OverDomo · {time.strftime('%d/%m/%Y')}", "playlist": None, "total": len(titres),
                              "reste": [{"nom": t["nom"], "artiste": t["artiste"]} for t in titres],
                              "ajoutes": [], "introuvables": []}
            while self.suivi["reste"] and not self._arret.is_set():
                self._suivant()
            return not self.suivi["reste"]
        finally:
            self.page.liberer()
            self._envoi.release()

    def arreter(self) -> None:
        self._arret.set()
        self.page.arreter()

    def _suivant(self):
        s = self.suivi
        titre = s["reste"][0]
        ident = self.page.trouver(titre["nom"], titre["artiste"])
        if self._arret.is_set():
            return
        if ident and ident not in s["ajoutes"]:
            try:
                self._ajouter(ident)
                s["ajoutes"].append(ident)
                self._refuses = 0
            except _Refus as refus:
                self._refuses += 1
                if not refus.titre or self._refuses == REFUS:
                    raise
                ident = None  # ce titre seul est refusé : la suite continue sans lui
        if not ident:
            s["introuvables"].append(f"{titre['nom']} de {titre['artiste']}")
        s["reste"].pop(0)
        self._garder()

    def _garder(self):
        config.ecrire(self._fichier, json.dumps(self.suivi, ensure_ascii=False))

    def _ajouter(self, ident):
        s = self.suivi
        if not s["playlist"]:
            s["playlist"] = self._demander("playlists", "snippet,status", {
                "snippet": {"title": s["nom"], "description": "Mes chanteurs favoris, choisis par OverDomo."},
                "status": {"privacyStatus": "private"}})["id"]
            self._garder()
        try:
            self._demander("playlistItems", "snippet", {"snippet": {
                "playlistId": s["playlist"], "resourceId": {"kind": "youtube#video", "videoId": ident}}})
        except _Refus as refus:
            if refus.raison == "videoAlreadyInPlaylist":  # la réponse au premier essai s'était perdue
                return
            if refus.raison == "playlistNotFound":
                s["playlist"] = None
                self._garder()
            raise

    def _demander(self, quoi, parties, contenu):
        for essai in range(ESSAIS):
            try:
                r = requests.post(API + quoi, params={"part": parties}, json=contenu, headers=self.compte.entete(), timeout=20)
            except requests.RequestException as e:
                raise OverDomoError("YouTube ne répond pas pour l'instant. Tu pourras continuer l'envoi.") from e
            if r.ok:
                return r.json()
            try:
                raison = r.json()["error"]["errors"][0]["reason"]
            except (ValueError, LookupError, TypeError):
                raison = f"erreur {r.status_code}"
            if r.status_code == 401 and raison != "youtubeSignupRequired":
                self.compte.expire = True
                raise OverDomoError(EXPIRE)
            # Une playlist toute neuve reste introuvable quelques secondes.
            passager = raison in ("rateLimitExceeded", "playlistNotFound") or r.status_code >= 500 or (
                r.status_code == 409 and raison != "videoAlreadyInPlaylist")
            if not passager or essai == ESSAIS - 1:
                raise _Refus(raison, r.status_code)
            time.sleep(2 ** essai)
