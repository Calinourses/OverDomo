"""Envoi de commandes en texte à Google Assistant (lumières, prises…)."""

import re
import threading
from html.parser import HTMLParser

import grpc
from gassist_text import TextAssistant
from google.auth.exceptions import GoogleAuthError, RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow

from . import OverDomoError, config

EXPIRE = "L'autorisation Google a expiré : clique sur « Connecter Google »."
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
    return re.sub(r"\s+", " ", " ".join(analyseur.morceaux)).strip()


class Assistant:
    def __init__(self, langue: str):
        self.langue = langue
        self._verrou = threading.Lock()
        self._connexion = threading.Lock()
        self._jeton = config.DOSSIER / "token.json"
        self.expire = False  # autorisation refusée par Google : il faut se reconnecter

    def connecte(self) -> bool:
        return self._jeton.exists() and not self.expire

    def connecter(self) -> None:
        """Ouvre le navigateur sur la page d'autorisation Google."""
        if not self._connexion.acquire(blocking=False):
            raise OverDomoError("Une connexion est déjà en cours dans le navigateur.")
        try:
            flux = InstalledAppFlow.from_client_secrets_file(str(config.secret_client()), SCOPES)
            identifiants = flux.run_local_server(
                port=0,
                timeout_seconds=300,
                success_message="OverDomo est connecté. Tu peux fermer cet onglet.",
                access_type="offline",
                prompt="consent",
            )
            config.ecrire(self._jeton, identifiants.to_json())
            self.expire = False
        except OverDomoError:
            raise
        except Exception as e:  # refus, délai dépassé, fichier invalide…
            raise OverDomoError(f"Connexion Google non aboutie : {e}") from e
        finally:
            self._connexion.release()

    def _identifiants(self) -> Credentials:
        if self.expire:
            raise OverDomoError(EXPIRE)
        if not self.connecte():
            raise OverDomoError("Google n'est pas encore connecté.")
        try:
            identifiants = Credentials.from_authorized_user_file(str(self._jeton), SCOPES)
            if not identifiants.valid:
                identifiants.refresh(Request())
                config.ecrire(self._jeton, identifiants.to_json())
            return identifiants
        except (RefreshError, ValueError) as e:
            if getattr(e, "retryable", False):  # panne passagère chez Google
                raise OverDomoError("Google ne répond pas pour l'instant. Réessaie.") from e
            self.expire = True
            raise OverDomoError(EXPIRE) from e
        except GoogleAuthError as e:
            raise OverDomoError("Google est injoignable. Vérifie la connexion Internet.") from e

    def dire(self, texte: str, langue: str | None = None) -> str:
        """Envoie une commande ; renvoie la réponse, vide si Google n'en donne pas."""
        texte = texte.strip()
        if not texte:
            raise OverDomoError("La commande est vide.")
        with self._verrou:
            identifiants = self._identifiants()
            try:
                with TextAssistant(
                    identifiants, language_code=langue or self.langue, display=True, deadline_sec=30
                ) as assistant:
                    reponse, html, _ = assistant.assist(texte)
            except grpc.RpcError as e:
                if e.code() == grpc.StatusCode.UNAUTHENTICATED:  # accès retiré dans le compte Google
                    self.expire = True
                    raise OverDomoError(EXPIRE) from e
                if e.code() == grpc.StatusCode.PERMISSION_DENIED:
                    raise OverDomoError(
                        "Google refuse l'accès : active « Google Assistant API » dans ton projet Google Cloud."
                    ) from e
                if e.code() == grpc.StatusCode.RESOURCE_EXHAUSTED:
                    raise OverDomoError("Trop de commandes envoyées à Google. Réessaie un peu plus tard.") from e
                raise OverDomoError(f"Google Assistant a échoué : {e.details()}") from e
        return reponse or html_en_texte(html)
