"""Envoi de commandes en texte à Google Assistant (lumières, prises…).

Les bibliothèques de Google, longues à charger, le sont à la première demande.
"""

import copy
import re
import threading
import time
from html.parser import HTMLParser

from . import OverDomoError
from .compte import EXPIRE, Compte

SIMULTANEES = 10  # demandes envoyées en même temps, au plus : une grande pièce part d'un coup
INACTIVE = 240  # secondes ; au-delà, la connexion a pu être coupée sans prévenir et bloquerait la demande
SCOPES = ["https://www.googleapis.com/auth/assistant-sdk-prototype"]


class _Texte(HTMLParser):
    def __init__(self):
        super().__init__()
        self.morceaux, self._ignore = [], 0

    def handle_starttag(self, tag, attrs):
        self._ignore += tag in ("style", "script")

    def handle_endtag(self, tag):
        if tag in ("style", "script") and self._ignore:
            self._ignore -= 1

    def handle_data(self, data):
        if not self._ignore:
            self.morceaux.append(data)


def html_en_texte(html: bytes | None) -> str:
    if not html:
        return ""
    analyseur = _Texte()
    analyseur.feed(html.decode("utf-8", "replace"))
    texte = re.sub(r"\s+", " ", " ".join(analyseur.morceaux)).strip()
    return re.split(r"\s*Essaye[rz] de dire", texte)[0]  # suggestions ajoutées par Google


class Assistant(Compte):
    def __init__(self, langue: str, jeton: str = "token.json", droits: list[str] = SCOPES):
        super().__init__(jeton, droits)
        self.langue = langue
        self._places = threading.Semaphore(SIMULTANEES)
        self._connexions = {}  # langue : (connexion ouverte, moment de sa dernière réponse)

    def _oublier(self) -> None:
        """Abandonne les connexions ouvertes ; les suivantes reliront le jeton."""
        with self._acces:
            self._identite = self._accordes = None
            anciennes, self._connexions = self._connexions, {}
        for connexion, _ in anciennes.values():
            connexion.close()

    fermer = _oublier

    def prechauffer(self) -> None:
        """À lancer en arrière-plan : charge les bibliothèques et renouvelle le jeton d'avance."""
        try:
            import gassist_text  # noqa: F401

            self._identifiants()
        except OverDomoError:
            pass  # la première vraie demande le dira

    def dire(self, texte: str, langue: str | None = None) -> str:
        """Envoie une commande ; renvoie la réponse, vide si Google n'en donne pas."""
        texte = texte.strip()
        if not texte:
            raise OverDomoError("La commande est vide.")
        import grpc
        from gassist_text import TextAssistant

        langue = langue or self.langue
        with self._places:
            while True:
                identifiants = self._identifiants()
                ouverte, vue = self._connexions.get(langue, (None, 0))
                neuve = ouverte is None or time.time() - vue > INACTIVE
                if neuve:
                    ouverte = TextAssistant(identifiants, language_code=langue, display=True, deadline_sec=30)
                # Même connexion pour les demandes simultanées, mais une conversation chacune.
                conversation = copy.copy(ouverte)
                conversation.is_new_conversation, conversation.conversation_state = True, None
                try:
                    reponse, html, _ = conversation.assist(texte)
                except grpc.RpcError as e:
                    self._connexions.pop(langue, None)
                    if not neuve and e.code() == grpc.StatusCode.UNAVAILABLE:
                        continue  # connexion coupée entre-temps, par exemple pendant une mise en veille
                    raise OverDomoError(self._expliquer(e, grpc.StatusCode)) from e
                self._connexions[langue] = ouverte, time.time()
                return html_en_texte(html) if not reponse else reponse

    def _expliquer(self, e, codes) -> str:
        if e.code() == codes.UNAUTHENTICATED:  # accès retiré dans le compte Google
            self.expire = True
            return EXPIRE
        if e.code() == codes.PERMISSION_DENIED:
            return "Google refuse l'accès : active « Google Assistant API » dans ton projet Google Cloud."
        if e.code() == codes.RESOURCE_EXHAUSTED:
            if "PerDay" in (e.details() or ""):
                return "Limite de Google atteinte pour aujourd'hui (500 demandes). Il répondra de nouveau vers 9 h du matin."
            return "Trop de commandes envoyées à Google. Réessaie dans une minute."
        return f"Google Assistant a échoué : {e.details()}"
