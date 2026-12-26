"""Pilotage local (Wi-Fi) des enceintes Google par le protocole Cast."""

import threading

import pychromecast
from pychromecast.error import PyChromecastError

from . import OverDomoError


class Enceintes:
    def __init__(self):
        self._casts = {}
        self._verrou = threading.Lock()
        self._recherche = None

    def demarrer(self) -> None:
        self._recherche = pychromecast.get_chromecasts(blocking=False, callback=self._trouvee)

    def arreter(self) -> None:
        if self._recherche:
            self._recherche.stop_discovery()
        for cast in list(self._casts.values()):
            cast.socket_client.disconnect()  # sans attendre la fin du fil d'exécution

    def _trouvee(self, cast) -> None:
        with self._verrou:
            if str(cast.uuid) in self._casts:
                return
            self._casts[str(cast.uuid)] = cast
            cast.start()

    def lister(self) -> list[dict]:
        with self._verrou:
            casts = list(self._casts.items())
        resultat = []
        for ident, cast in casts:
            etat, media = cast.status, cast.media_controller.status
            resultat.append({
                "id": ident,
                "nom": cast.name,
                "modele": cast.model_name,
                "pret": etat is not None,
                "volume": round(etat.volume_level * 100) if etat else None,
                "muet": bool(etat and etat.volume_muted),
                "etat": media.player_state if media else None,
                "titre": " · ".join(filter(None, (media.artist, media.title))) if media else None,
                "suivant": bool(media and media.supports_queue_next),
                "precedent": bool(media and media.supports_queue_prev),
                "deplacable": bool(media and media.supports_seek and media.duration),
                "position": media.adjusted_current_time if media else None,
                "duree": media.duration if media else None,
            })
        return sorted(resultat, key=lambda e: e["nom"] or "")

    def commander(self, ident: str, action: str, valeur=None) -> None:
        cast = self._casts.get(ident)
        if cast is None:
            raise OverDomoError("Enceinte introuvable sur le réseau.")
        media = cast.media_controller
        try:
            cast.wait(timeout=8)
            if action == "volume":
                cast.set_volume(max(0, min(100, int(valeur))) / 100)
            elif action == "muet":
                cast.set_volume_muted(bool(valeur))
            elif action == "ecouter":
                media.play_media(valeur["url"], valeur.get("type", "audio/mpeg"), title=valeur["nom"])
                media.block_until_active(timeout=10)
                if media.status.media_session_id is None:
                    raise OverDomoError("L'enceinte n'a pas pu lancer cette écoute.")
            elif action == "stop":
                cast.quit_app()
            elif action in ("lecture", "pause", "suivant", "precedent", "position"):
                if media.status.media_session_id is None:
                    raise OverDomoError("Rien n'est en cours de lecture sur cette enceinte.")
                if action == "position":
                    media.seek(max(0.0, float(valeur)))
                else:
                    {"lecture": media.play, "pause": media.pause,
                     "suivant": media.queue_next, "precedent": media.queue_prev}[action]()
            else:
                raise OverDomoError(f"Action inconnue : {action}")
        except PyChromecastError as e:
            raise OverDomoError(f"« {cast.name} » n'a pas exécuté la commande : {e}") from e
