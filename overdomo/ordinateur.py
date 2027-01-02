"""Écoute sur ce PC : casque, haut-parleurs ou toute autre sortie audio.

Radios et podcasts passent par le lecteur intégré à Windows, la musique par YouTube Music.
"""

import re
import threading
import time
from datetime import timedelta

from winrt.windows.devices.enumeration import DeviceClass, DeviceInformation
from winrt.windows.foundation import Uri
from winrt.windows.media import MediaPlaybackType
from winrt.windows.media.core import MediaSource
from winrt.windows.media.devices import AudioDeviceRole, MediaDevice
from winrt.windows.media.playback import MediaPlaybackItem, MediaPlaybackState, MediaPlayer

from . import OverDomoError

PC = "pc"
PATIENCE = 20  # secondes laissées à une radio pour démarrer
JOUR = 86400  # Windows annonce une durée immense pour une radio en direct
SORTIE_ABSENTE = range(0xC00D4E85, 0xC00D4E88)  # codes de Windows : sortie absente, occupée ou débranchée
WINDOWS = {"id": "", "nom": "Choix de Windows", "detail": "", "casque": False}
_ETATS = {MediaPlaybackState.PLAYING: "PLAYING", MediaPlaybackState.PAUSED: "PAUSED"}
_GENERIQUE = re.compile(r"haut-parleurs?|speakers?|casque|oreillette|écouteurs?|head(phones?|set)|sortie|digital", re.I)
_CASQUE = re.compile(r"casque|oreillette|écouteurs?|head(phones?|set)|(ear|air)?(buds|pods)", re.I)
_VIRTUELLE = re.compile(r"voicemeeter|cable|virtual|broadcast", re.I)


def decrire(ident: str, nom: str) -> dict:
    """« Haut-parleurs (Yeti Classic) » se reconnaît mieux à « Yeti Classic »."""
    parties = re.fullmatch(r"(.*?) \((.*)\)", nom)
    genre, appareil = parties.groups() if parties else (nom, "")
    if appareil and _GENERIQUE.match(genre):
        genre, appareil = appareil, genre
    return {"id": ident, "nom": genre, "detail": appareil, "casque": bool(_CASQUE.search(nom))}


class Ordinateur:
    """Se commande comme une enceinte (voir Enceintes). Tout sauf etat() s'appelle hors du fil graphique."""

    def __init__(self, reglages: dict, youtube):
        self.youtube = youtube
        self.sortie, self._volume = reglages.get("sortie") or WINDOWS, reglages.get("volume", 50)
        self._muet, self._lecteur, self._media, self._verrou = False, None, None, threading.RLock()

    def reglages(self) -> dict:
        return {"sortie": self.sortie, "volume": self._volume}

    def etat(self) -> dict:
        fiche = {"id": PC, "nom": "Mon PC", "modele": "", "pret": True, "volume": self._volume, "muet": self._muet}
        if self.youtube.active:
            return fiche | self.youtube.etat()
        media, lecteur, etat, position, duree = self._media, self._lecteur, "IDLE", None, None
        if media:
            etat = "BUFFERING"
        if media and lecteur:
            try:
                seance = lecteur.playback_session
                etat = _ETATS.get(seance.playback_state, "BUFFERING")
                duree = seance.natural_duration.total_seconds()
                duree = duree if 0 < duree < JOUR else None
                position = seance.position.total_seconds()
            except OSError:
                pass  # lecteur fermé entre-temps
        return fiche | {"etat": etat, "titre": media and media["nom"], "suivant": False, "precedent": False,
                        "deplacable": bool(duree), "position": position, "duree": duree}

    def commander(self, _ident: str, action: str, valeur=None) -> None:
        try:
            if action == "ecouter":
                self.youtube.arreter()
                self._media = valeur  # interrompt une écoute qui n'a pas encore démarré
                with self._verrou:
                    if self._media is valeur:
                        self._lancer(valeur)
            elif action == "stop":
                self.arreter()
            elif action == "volume":
                self._volume = max(0, min(100, int(valeur)))
                if self._lecteur:
                    self._lecteur.volume = self._volume / 100
                elif self.youtube.lancee:
                    self.youtube.commander("volume", self._volume)
            elif action == "muet":
                self._muet = bool(valeur)
                if self._lecteur:
                    self._lecteur.is_muted = self._muet
                elif self.youtube.lancee:
                    self.youtube.couper(self._muet)
            elif self.youtube.active:
                if self.youtube.lancee:
                    self.youtube.commander(action, valeur)
            elif self._media is None or self._lecteur is None:
                raise OverDomoError("Rien n'est en cours de lecture sur ce PC.")
            elif action == "position":
                self._lecteur.playback_session.position = timedelta(seconds=max(0.0, float(valeur)))
            else:
                {"lecture": self._lecteur.play, "pause": self._lecteur.pause}[action]()
        except OSError as e:
            raise OverDomoError(f"Windows n'a pas exécuté la commande : {e}") from e

    def jouer_musique(self, titre: str, artiste: str, melange: bool, video: str | None = None) -> str:
        """Lance une musique sur YouTube Music, et donne le nom de la piste trouvée."""
        self._media = None
        self._fermer()
        return self.youtube.jouer(titre, artiste, melange, self._regler_youtube, video)

    def _regler_youtube(self):
        self.youtube.commander("volume", self._volume)
        self.youtube.couper(self._muet)
        if not self.youtube.sortir_sur([self.sortie["nom"], self.sortie["detail"]] if self.sortie["id"] else []):
            raise OverDomoError(self._expliquer(SORTIE_ABSENTE[0]))

    def arreter(self) -> None:
        self.youtube.arreter()
        self._media = None
        self._fermer()

    # --- Sorties audio ---

    def sorties(self) -> list[dict]:
        """Le choix de Windows, puis les vrais appareils, puis les sorties virtuelles (Voicemeeter…)."""
        try:
            trouvees = [decrire(d.id, d.name) for d in DeviceInformation.find_all_async_device_class(DeviceClass.AUDIO_RENDER).get()]
            habituelle = MediaDevice.get_default_audio_render_id(AudioDeviceRole.DEFAULT)
        except OSError as e:
            raise OverDomoError("Windows ne donne pas la liste des sorties audio.") from e
        actuelle = next((s["nom"] for s in trouvees if s["id"] == habituelle), "")
        trouvees.sort(key=lambda s: (bool(_VIRTUELLE.search(s["nom"] + s["detail"])), not s["casque"], s["nom"].lower()))
        return [{**WINDOWS, "detail": f"En ce moment : {actuelle}" if actuelle else ""}, *trouvees]

    def choisir_sortie(self, sortie: dict) -> None:
        """Change de sortie, même pendant une écoute, qui reprend au même endroit."""
        with self._verrou:
            avant, media, etat = self.sortie, self._media, self.etat()
            self.sortie = sortie
            if self.youtube.active:
                try:
                    return self._regler_youtube() if self.youtube.lancee else None
                except OverDomoError:
                    self.sortie = avant
                    raise
            if media is None:
                return
            reprise = media, etat["position"] if etat["duree"] else 0, etat["etat"] == "PAUSED"
            try:
                self._lancer(*reprise)
            except OverDomoError:
                self.sortie, self._media = avant, media
                self._lancer(*reprise)
                raise

    # --- Lecture ---

    def _lancer(self, media, position=0, pause=False):
        """Un lecteur neuf à chaque fois : après l'échec d'une sortie, l'ancien ne répond plus.

        L'écoute est abandonnée sans erreur dès que _media change : arrêt, ou autre choix de l'utilisateur.
        """
        self._fermer()
        pannes, lecteur = [], None
        try:
            lecteur = MediaPlayer()
            lecteur.volume, lecteur.is_muted = self._volume / 100, self._muet
            if self.sortie["id"]:
                lecteur.audio_device = DeviceInformation.create_from_id_async(self.sortie["id"]).get()
            lecteur.add_media_failed(lambda _, panne: (pannes.append(panne.extended_error_code.value), self._finie(media)))
            lecteur.add_media_ended(lambda *_: self._finie(media))
            element = MediaPlaybackItem(MediaSource.create_from_uri(Uri(media["url"])))
            fiche = element.get_display_properties()  # montrée par Windows avec les touches multimédias
            fiche.type, fiche.music_properties.title = MediaPlaybackType.MUSIC, media["nom"]
            element.apply_display_properties(fiche)
            self._lecteur = lecteur
            lecteur.source = element
            lecteur.play()
            limite = time.time() + PATIENCE
            while self._media is media and lecteur.playback_session.playback_state != MediaPlaybackState.PLAYING:
                if time.time() > limite:
                    pannes.append(0)
                    break
                time.sleep(0.05)
            if self._media is media and not pannes:
                if position:
                    lecteur.playback_session.position = timedelta(seconds=position)
                if pause:
                    lecteur.pause()
                return
        except OSError as e:
            if self._media is media:  # sinon, le lecteur a été fermé par un arrêt
                pannes.append(e.winerror or 0)
        self._finie(media)
        if self._lecteur is lecteur:
            self._lecteur = None
        if lecteur:
            lecteur.close()
        if pannes:
            raise OverDomoError(self._expliquer(pannes[0]))

    def _finie(self, media):
        if self._media is media:
            self._media = None

    def _fermer(self):
        lecteur, self._lecteur = self._lecteur, None
        if lecteur:
            lecteur.close()

    def _expliquer(self, code):
        if code & 0xFFFFFFFF in SORTIE_ABSENTE:
            nom = f"« {self.sortie['nom']} »" if self.sortie["id"] else "La sortie audio de Windows"
            return f"{nom} ne répond pas. Vérifie que l'appareil est allumé, ou choisis une autre sortie."
        return "Le PC n'a pas pu lancer cette écoute."
