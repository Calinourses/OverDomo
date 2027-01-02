"""Les playlists d'OverDomo, et leur copie dans un compte YouTube Music.

Tout changement se fait d'abord ici. envoyer() le porte sur YouTube par l'accès officiel (YouTube Data API), et la page cachée
de YouTube Music trouve les titres ; relire() rapporte ce qui a été changé là-bas, par exemple depuis un téléphone.
"""

import json
import math
import threading
import time
import uuid

import requests

from . import OverDomoError, annuaires, config
from .compte import EXPIRE, Compte
from .youtube import YouTube

DROITS = ["https://www.googleapis.com/auth/youtube"]
API = "https://www.googleapis.com/youtube/v3/"
ACCES = {"private": "Privée", "unlisted": "Avec le lien", "public": "Publique"}
PAR_JOUR = 199  # changements acceptés par YouTube : 10 000 points par jour, 50 par changement
ESSAIS = 4  # YouTube refuse parfois un ajout qui suit le précédent de trop près
REFUS = 3  # titres refusés à la suite : le problème ne vient plus des titres
RECENT = 120  # secondes pendant lesquelles YouTube peut encore montrer la playlist d'avant un changement
REMISE = 8 * 3600 + 300  # la limite du jour est remise à zéro à minuit en Californie : 8 h UTC au plus tard
PAUSE = 300  # secondes avant de réessayer, quand YouTube ne répond pas
_EXPLICATIONS = {
    "accessNotConfigured": "YouTube n'est pas encore activé dans ton projet Google. Ouvre « Mon compte », puis clique sur « Activer "
                           "YouTube », attends quelques minutes, puis recommence.",
    "youtubeSignupRequired": "Ce compte n'a pas de chaîne YouTube, et Google en demande une pour créer une playlist. "
                             "Crée-la sur youtube.com, puis recommence.",
    "playlistNotFound": "Cette playlist n'est plus dans ton compte YouTube Music. Clique sur « Envoyer » pour l'y remettre.",
    "maxPlaylistExceeded": "Ton compte YouTube a déjà le nombre maximal de playlists.",
    "playlistContainsMaximumNumberOfVideos": "Cette playlist est pleine sur YouTube.",
    "quotaExceeded": f"Limite de YouTube atteinte pour aujourd'hui : environ {PAR_JOUR} changements. La suite partira toute seule "
                     "demain après 9 h, si OverDomo est ouvert."}


class Refus(OverDomoError):
    def __init__(self, raison, code):
        super().__init__(_EXPLICATIONS.get(raison, f"YouTube a refusé la demande ({raison})."))
        self.raison, self.titre = raison, code in (400, 404) and raison not in _EXPLICATIONS


class Injoignable(OverDomoError):
    """Panne passagère : l'envoi reprendra tout seul."""


def jours(changements: int) -> int:
    return math.ceil(changements / PAR_JOUR)


def _cle(titre: dict) -> str:
    return f"{titre['nom']} de {titre['artiste']}"


class Collection:
    """fiches : une par playlist. Ses listes sont remplacées, jamais modifiées sur place : plusieurs fils les lisent.

    id, nom (vide : celui de ses chanteurs), acces, chanteurs [{id, nom}], titres, lue (faux : ses titres sont encore à lire),
    ecartes (chansons retirées à la main, qui ne reviennent pas toutes seules) et envoi (à envoyer, ou à finir d'envoyer).
    Sur YouTube : youtube (son identifiant, ou None), base (nom et accès), mis (vidéos, dans l'ordre), nombre (de titres),
    change (moment du dernier changement envoyé) et perdue (identifiant d'avant, si elle a disparu du compte).
    """

    def __init__(self, compte: Compte, page: YouTube):
        self.compte, self.page = compte, page
        self.en_envoi = self.avancement = None  # playlist en cours d'envoi, et (changements faits, prévus)
        self.en_composition = None  # playlist qui se remplit
        self.reprise = 0  # heure avant laquelle YouTube ne veut plus rien recevoir
        self._verrou, self._composition, self._ferme = threading.RLock(), threading.Lock(), False
        self._elements = {}  # playlist : {vidéo : identifiants de ses places sur YouTube}
        self._desordre = set()  # playlists que YouTube trie lui-même
        lu = config.lire("playlists.json") or self._migrer()
        self.fiches, self._videos = lu["fiches"], lu["videos"]  # vidéo de chaque titre déjà cherché ; None : introuvable

    @staticmethod
    def _migrer():
        """« Ma playlist » et sa copie, telles que les gardait la version 2027.1.2.439."""
        avant, suivi = config.lire("playlist.json"), config.lire("import.json")
        if not avant.get("titres"):
            return {"fiches": [], "videos": {}}
        noms = {t["artiste_id"]: t["artiste"] for t in avant["titres"]}
        return {"videos": suivi.get("ids", {}), "fiches": [{
            **_fiche(), "nom": suivi.get("nom") or "Ma playlist", "titres": avant["titres"],
            "chanteurs": [{"id": i, "nom": noms[i]} for i in avant["chanteurs"] if i in noms],
            "youtube": suivi.get("playlist"), "mis": suivi.get("mis", []), "base": {"nom": suivi.get("nom")}}]}

    def garder(self, fiche: dict | None = None) -> None:
        """Enregistre tout ; une playlist qui vient d'être créée prend place en tête."""
        with self._verrou:
            if fiche and not self.trouver(fiche["id"]):
                self.fiches = [fiche, *self.fiches]
            config.ecrire(config.DOSSIER / "playlists.json", json.dumps(
                {"fiches": self.fiches, "videos": self._videos}, ensure_ascii=False))

    def trouver(self, ident: str | None) -> dict | None:
        return next((f for f in self.fiches if f["id"] == ident), None)

    def fermer(self) -> None:
        """Un envoi interrompu ici reprendra au prochain démarrage."""
        self._ferme = True
        self.page.arreter()
        self.page.fermer()

    # --- Modifier, sans rien envoyer ---

    @staticmethod
    def nouvelle() -> dict:
        """Une playlist vide ; garder() la retient."""
        return _fiche()

    @staticmethod
    def nom(fiche: dict) -> str:
        return fiche["nom"] or ", ".join(c["nom"] for c in fiche["chanteurs"][:3]) or "Nouvelle playlist"

    def basculer_chanteur(self, fiche: dict, artiste: dict) -> bool:
        """Ajoute ce chanteur, ou le retire avec ses titres. composer() remplit ensuite la playlist."""
        with self._verrou:
            reste = [c for c in fiche["chanteurs"] if c["id"] != artiste["id"]]
            ajout = len(reste) == len(fiche["chanteurs"])
            if not ajout:
                fiche["titres"] = [t for t in fiche["titres"] if t["artiste_id"] != artiste["id"]]
            fiche["chanteurs"] = [*reste, {"id": artiste["id"], "nom": artiste["nom"]}] if ajout else reste
            self.garder(fiche)
        return ajout

    def composer(self, fiche: dict, autres=False) -> None:
        """Remplit la playlist avec ses chanteurs ; à appeler hors du fil graphique."""
        with self._composition:
            self.en_composition = fiche
            try:
                while True:
                    chanteurs, avant = fiche["chanteurs"], fiche["titres"]
                    titres = annuaires.composer(chanteurs, avant, fiche["ecartes"], autres)
                    with self._verrou:
                        if fiche["chanteurs"] is chanteurs and fiche["titres"] is avant:  # sinon, elle a changé entre-temps
                            fiche["titres"] = titres
                            return self.garder(fiche)
            finally:
                self.en_composition = None

    def ajouter(self, fiche: dict, titre: dict) -> None:
        with self._verrou:
            chanson = annuaires.chanson(titre)
            fiche["ecartes"] = [e for e in fiche["ecartes"] if tuple(e) != chanson]
            fiche["titres"] = [*fiche["titres"], {**titre, "choisi": True}]
            self.garder(fiche)

    def retirer(self, fiche: dict, titre: dict) -> None:
        with self._verrou:
            fiche["titres"] = [t for t in fiche["titres"] if t is not titre]
            fiche["ecartes"] = [*fiche["ecartes"], [*annuaires.chanson(titre)]]
            self.garder(fiche)

    def supprimer(self, fiche: dict) -> None:
        """Ici et sur YouTube ; à appeler hors du fil graphique."""
        if fiche["youtube"]:
            try:
                self.demander("DELETE", "playlists", {"id": fiche["youtube"]})
            except Refus as refus:
                if refus.raison != "playlistNotFound":  # sinon, elle l'est déjà
                    raise
        with self._verrou:
            self.fiches = [f for f in self.fiches if f is not fiche]
            self.garder()

    # --- Comparer avec YouTube ---

    def video(self, titre: dict) -> str | None:
        """Vidéo d'un titre ; None s'il est introuvable, et vide s'il n'a pas encore été cherché."""
        return titre["video"] if "video" in titre else self._videos.get(_cle(titre), "")

    def _noter(self, titre, video):
        with self._verrou:
            if "video" in titre:
                titre["video"] = video
            else:
                self._videos[_cle(titre)] = video

    def bilan(self, fiche: dict) -> tuple[list, list, list]:
        """Titres à ajouter, vidéos à retirer et titres introuvables, pour que YouTube suive cette playlist."""
        with self._verrou:
            mis, voulus, ajouts, introuvables = set(fiche["mis"]), set(), [], []
            for t in fiche["titres"]:
                video = self.video(t)
                if video is None:
                    introuvables.append(t)
                elif video not in mis and (not video or video not in voulus):
                    ajouts.append(t)
                voulus.add(video)
            return ajouts, [v for v in fiche["mis"] if v not in voulus], introuvables

    def changements(self, fiche: dict) -> int:
        """Nombre de changements à envoyer, avec le nom et l'accès."""
        ajouts, retraits, _ = self.bilan(fiche)
        return len(ajouts) + len(retraits) + (not fiche["youtube"] or self._renommee(fiche))

    def _renommee(self, fiche):
        return any(fiche["base"].get(c, fiche[c]) != fiche[c] for c in ("nom", "acces"))

    # --- Lire YouTube ---

    def lire_listes(self) -> None:
        """Ajoute les playlists faites sur YouTube, et oublie celles qui n'y sont plus."""
        if time.time() < self.reprise:
            return
        lues = {e["id"]: e for e in self._pages("playlists", {"part": "snippet,status,contentDetails", "mine": "true"})}
        with self._verrou:
            gardees = []
            for f in self.fiches:
                if not f["youtube"] and f["perdue"] in lues:  # le bon compte est revenu
                    f |= {"youtube": f["perdue"], "perdue": None, "mis": [], "base": {}}
                e = lues.pop(f["youtube"], None)
                if e:
                    if f is not self.en_envoi and not self._recente(f):
                        self._suivre(f, e)
                elif f["youtube"] and not self._recente(f):
                    self._perdre(f)
                    if not f["chanteurs"]:
                        continue  # elle n'existait que là-bas
                gardees.append(f)
            for ident, e in lues.items():
                f = _fiche() | {"youtube": ident, "lue": False}
                self._suivre(f, e)
                gardees.append(f)
            self.fiches = gardees
            self.garder()

    def relire(self, fiche: dict) -> None:
        """Rapporte les titres ajoutés, retirés ou déplacés sur YouTube, sans perdre ce qui reste à envoyer."""
        if not fiche["youtube"] or fiche["lue"] and (self._recente(fiche) or time.time() < self.reprise):
            return
        avant = fiche["change"]
        try:
            lus = self._lire(fiche)
        except Refus as refus:
            if refus.raison == "playlistNotFound":
                self._perdre(fiche)
                self.garder()
            raise
        with self._verrou:
            if self.en_envoi is not fiche and fiche["change"] == avant:  # sinon, ce qui a été lu est déjà dépassé
                self._fusionner(fiche, lus)
                self.garder()

    def _recente(self, fiche):
        return time.time() - fiche["change"] < RECENT

    def _suivre(self, fiche, distante):
        """Un nom ou un accès changé sur YouTube remplace celui d'ici, sauf s'il a aussi changé ici."""
        lu = {"nom": distante["snippet"]["title"], "acces": distante["status"]["privacyStatus"]}
        fiche |= {c: v for c, v in lu.items() if fiche["base"].get(c, fiche[c]) == fiche[c]}
        fiche |= {"base": lu, "nombre": distante.get("contentDetails", {}).get("itemCount", fiche["nombre"])}

    def _perdre(self, fiche):
        fiche |= {"perdue": fiche["youtube"], "youtube": None, "mis": [], "base": {}, "lue": True, "envoi": False}

    def _lire(self, fiche):
        """(place, vidéo, nom, artiste) de chaque titre ; sans artiste, la vidéo n'est plus disponible."""
        return [(e["id"], e["snippet"]["resourceId"]["videoId"], e["snippet"]["title"],
                 e["snippet"].get("videoOwnerChannelTitle", "").removesuffix(" - Topic"))
                for e in self._pages("playlistItems", {"part": "snippet", "playlistId": fiche["youtube"]})]

    def _fusionner(self, fiche, lus):
        places, base = {}, set(fiche["mis"])
        for place, video, *_ in lus:
            places.setdefault(video, []).append(place)
        retires = [t for t in fiche["titres"] if (v := self.video(t)) in base and v not in places]
        ici = [t for t in fiche["titres"] if t not in retires]
        attendus = {v: t for t in reversed(ici) if (v := self.video(t))}
        titres, mis = [], []
        for _, video, nom, artiste in lus:
            if video in mis or not (artiste or video in base):
                continue
            mis.append(video)
            if video in attendus:
                titres.append(attendus[video])
            elif video not in base:
                titres.append(annuaires.titre_lu(nom, artiste, video))
        avant = None
        for t in ici:  # ce qui n'est pas encore là-bas garde sa place, après le même titre qu'ici
            if self.video(t) not in places:
                titres.insert(next((n + 1 for n, x in enumerate(titres) if x is avant), 0), t)
            if any(x is t for x in titres):
                avant = t
        fiche |= {"titres": titres, "mis": mis, "lue": True, "nombre": len(mis),
                  "ecartes": [*fiche["ecartes"], *([*annuaires.chanson(t)] for t in retires)]}
        self._elements[fiche["id"]] = places

    # --- Envoyer ---

    def demander_envoi(self, fiche: dict) -> None:
        with self._verrou:
            fiche |= {"nom": self.nom(fiche), "envoi": True}
            self.garder(fiche)

    def arreter(self, fiche: dict) -> None:
        fiche["envoi"] = False
        if self.en_envoi is fiche:
            self.page.arreter()
        self.garder()

    def connecte(self) -> bool:
        """Vrai si le compte est connecté et donne accès à ses playlists."""
        return self.compte.connecte() and self.compte.permet(DROITS)

    def a_envoyer(self) -> dict | None:
        """Réserve la prochaine playlist à envoyer, s'il y en a une ; envoyer() doit suivre."""
        if self.en_envoi or self._ferme or time.time() < self.reprise:
            return None
        fiche = next((f for f in self.fiches if f["envoi"]), None)
        if fiche and self.connecte():
            self.en_envoi, self.avancement = fiche, (0, 0)
            return fiche
        return None

    def envoyer(self, fiche: dict) -> bool:
        """Crée la playlist sur YouTube, ou y change ce qui a changé ici ; faux après arreter().

        Chaque changement est noté sur le disque : interrompu, l'envoi reprend où il en était.
        """
        try:
            distante = self._verifier(fiche) if fiche["youtube"] else self._creer(fiche)
            prevus = refuses = 0
            while fiche["envoi"] and not self._ferme:
                ajouts, retraits, _ = self.bilan(fiche)
                restants = len(ajouts) + len(retraits)
                prevus = max(prevus, restants)
                self.avancement = prevus - restants, prevus
                if self._renommee(fiche):
                    self._nommer(fiche, distante)
                elif ajouts:  # avant les retraits : la playlist n'est jamais vide si la limite du jour coupe l'envoi en deux
                    refuses = self._ajouter(fiche, ajouts[0], refuses)
                elif retraits:
                    self._retirer(fiche, retraits[0])
                else:
                    fiche |= {"envoi": False, "nombre": len(fiche["mis"])}
                    return True
                self.garder()
            return False
        except Refus as refus:
            if refus.raison != "quotaExceeded":
                fiche["envoi"] = False
            raise
        except Injoignable:
            self.reprise = time.time() + PAUSE
            raise
        except Exception:
            fiche["envoi"] = self.compte.expire  # il reprendra une fois le compte reconnecté
            raise
        finally:
            self.en_envoi = self.avancement = None
            self.garder()
            self.page.liberer()

    def _verifier(self, fiche):
        """Ce que YouTube sait de la playlist ; ses titres sont relus, sauf juste après un changement."""
        recente = fiche["lue"] and self._recente(fiche)
        for essai in range(2):  # une playlist toute neuve reste introuvable quelques secondes
            if lues := self.demander("GET", "playlists", {"part": "snippet,status", "id": fiche["youtube"]})["items"]:
                break
            if not essai:
                time.sleep(3)
        else:
            if recente:
                return {}
            self._perdre(fiche)
            raise Refus("playlistNotFound", 404)
        lus = None if recente else self._lire(fiche)
        with self._verrou:
            self._suivre(fiche, lues[0])
            if not recente:
                self._fusionner(fiche, lus)
        return lues[0]["snippet"]

    def _creer(self, fiche):
        snippet = {"title": fiche["nom"], "description": "Créée avec OverDomo."}
        ident = self.demander("POST", "playlists", {"part": "snippet,status"}, {
            "snippet": snippet, "status": {"privacyStatus": fiche["acces"]}})["id"]
        fiche |= {"youtube": ident, "perdue": None, "mis": [], "change": time.time(),
                  "base": {"nom": snippet["title"], "acces": fiche["acces"]}}
        self.garder()
        return snippet

    def _nommer(self, fiche, distante):
        base = {"nom": self.nom(fiche), "acces": fiche["acces"]}
        self.demander("PUT", "playlists", {"part": "snippet,status"}, {
            "id": fiche["youtube"], "status": {"privacyStatus": base["acces"]},
            "snippet": {  # YouTube efface ce qui n'est pas renvoyé avec le nom
                **{c: distante[c] for c in ("description", "defaultLanguage") if distante.get(c)}, "title": base["nom"]}})
        fiche |= {"nom": fiche["nom"] or base["nom"], "base": base, "change": time.time()}

    def _ajouter(self, fiche, titre, refuses):
        """Renvoie le nombre de titres refusés à la suite."""
        video = self.video(titre)
        if not video:
            video = self.page.trouver(titre["nom"], titre["artiste"])
            if fiche["envoi"] and not self._ferme:
                self._noter(titre, video)
            return refuses  # l'ajout vient au tour suivant, si la playlist n'a pas changé entre-temps
        with self._verrou:
            rang = next((n for n, t in enumerate(fiche["titres"]) if t is titre), None)
            if rang is None:  # retiré à l'instant
                return refuses
            avant = [v for t in fiche["titres"][:rang] if (v := self.video(t)) in fiche["mis"]]
            place = fiche["mis"].index(avant[-1]) + 1 if avant else 0
        try:
            element = self._inserer(fiche, video, place)
        except Refus as refus:
            if not refus.titre or refuses + 1 == REFUS:
                raise
            self._noter(titre, None)  # ce titre seul est refusé : la suite continue sans lui
            return refuses + 1
        with self._verrou:
            fiche |= {"mis": [*fiche["mis"][:place], video, *fiche["mis"][place:]], "change": time.time()}
            if element and fiche["id"] in self._elements:
                self._elements[fiche["id"]].setdefault(video, []).append(element)
        return 0

    def _inserer(self, fiche, video, place):
        snippet = {"playlistId": fiche["youtube"], "resourceId": {"kind": "youtube#video", "videoId": video}}
        try:
            rang = {"position": place} if place < len(fiche["mis"]) and fiche["id"] not in self._desordre else {}
            return self.demander("POST", "playlistItems", {"part": "snippet"}, {"snippet": snippet | rang}).get("id")
        except Refus as refus:
            if refus.raison == "manualSortRequired" and rang:
                self._desordre.add(fiche["id"])
                return self._inserer(fiche, video, place)
            if refus.raison == "playlistNotFound":
                self._perdre(fiche)
            if refus.raison != "videoAlreadyInPlaylist":  # sinon, la réponse au premier essai s'était perdue
                raise

    def _retirer(self, fiche, video):
        places = self._elements.get(fiche["id"], {})
        if video not in places:
            places = {}
            for place, v, *_ in self._lire(fiche):
                places.setdefault(v, []).append(place)
            self._elements[fiche["id"]] = places
        for place in places.pop(video, ()):
            try:
                self.demander("DELETE", "playlistItems", {"id": place})
            except Refus as refus:
                if refus.raison != "playlistItemNotFound":
                    raise
        fiche |= {"mis": [v for v in fiche["mis"] if v != video], "change": time.time()}

    # --- Une demande à YouTube ---

    def _pages(self, quoi, parametres):
        elements, suite = [], {}
        while True:
            page = self.demander("GET", quoi, {**parametres, "maxResults": 50, **suite})
            elements += page["items"]
            if not page.get("nextPageToken"):
                return elements
            suite = {"pageToken": page["nextPageToken"]}

    def demander(self, methode: str, quoi: str, parametres: dict, contenu: dict | None = None) -> dict:
        for essai in range(ESSAIS):
            try:
                entete = self.compte.entete()
            except OverDomoError as e:
                if self.compte.expire or not self.compte.connecte():
                    raise
                raise Injoignable(str(e)) from e
            try:
                r = requests.request(methode, API + quoi, params=parametres, json=contenu, headers=entete, timeout=20)
            except requests.RequestException as e:
                raise Injoignable("YouTube ne répond pas pour l'instant.") from e
            if r.ok:
                return r.json() if r.content else {}
            try:
                raison = r.json()["error"]["errors"][0]["reason"]
            except (ValueError, LookupError, TypeError):
                raison = f"erreur {r.status_code}"
            if r.status_code == 401 and raison != "youtubeSignupRequired":
                self.compte.expire = True
                raise OverDomoError(EXPIRE)
            if raison == "quotaExceeded":
                self.reprise = (time.time() - REMISE) // 86400 * 86400 + 86400 + REMISE
            passager = raison in ("rateLimitExceeded", "playlistNotFound") or r.status_code >= 500 or (
                r.status_code == 409 and raison != "videoAlreadyInPlaylist")
            if not passager or essai == ESSAIS - 1:
                raise Refus(raison, r.status_code)
            time.sleep(2 ** essai)


def _fiche() -> dict:
    return {"id": uuid.uuid4().hex, "nom": "", "acces": "private", "chanteurs": [], "titres": [], "lue": True, "ecartes": [],
            "envoi": False, "youtube": None, "base": {}, "mis": [], "nombre": 0, "change": 0, "perdue": None}
