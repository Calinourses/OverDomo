"""Envoi de commandes en texte à Google Assistant (lumières, prises…).

Les bibliothèques de Google, longues à charger, le sont à la première demande.
"""

import base64
import copy
import json
import re
import threading
import time
from html.parser import HTMLParser

from . import OverDomoError, config

EXPIRE = "L'autorisation Google a expiré : clique sur « Connecter Google »."
SIMULTANEES = 10  # demandes envoyées en même temps, au plus : une grande pièce part d'un coup
INACTIVE = 240  # secondes ; au-delà, la connexion a pu être coupée sans prévenir et bloquerait la demande
SCOPES = ["https://www.googleapis.com/auth/assistant-sdk-prototype"]
IDENTITE = ["openid", "https://www.googleapis.com/auth/userinfo.email"]  # demandés à la connexion, pour montrer le compte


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


def _adresse(jeton_identite: str | None) -> str:
    """Adresse e-mail contenue dans la réponse de Google ; vide si elle est illisible."""
    try:
        contenu = jeton_identite.split(".")[1]
        return json.loads(base64.urlsafe_b64decode(contenu + "=" * (-len(contenu) % 4)))["email"]
    except (AttributeError, IndexError, KeyError, ValueError):
        return ""


class Assistant:
    def __init__(self, langue: str, jeton: str = "token.json"):
        self.langue = langue
        self._places = threading.Semaphore(SIMULTANEES)
        self._acces = threading.Lock()  # une seule lecture ou un seul renouvellement du jeton à la fois
        self._connexion = threading.Lock()
        self._flux, self._annulee = None, False  # connexion en attente dans le navigateur
        self._identite, self._connexions = None, {}  # langue : (connexion ouverte, moment de sa dernière réponse)
        self._jeton = config.DOSSIER / jeton
        self.expire = False  # autorisation refusée par Google : il faut se reconnecter

    def connecte(self) -> bool:
        return self._jeton.exists() and not self.expire

    def enregistre(self) -> bool:
        """Vrai si un compte a été choisi, même si son autorisation a expiré."""
        return self._jeton.exists()

    def retirer(self) -> None:
        """Oublie le compte sur ce PC."""
        with self._acces:
            self._jeton.unlink(missing_ok=True)
        self._oublier()
        self.expire = False

    def compte(self) -> str:
        """Adresse du compte Google connecté ; vide si elle n'est pas connue."""
        try:
            return json.loads(self._jeton.read_text("utf-8")).get("account", "") if self.connecte() else ""
        except (OSError, ValueError):
            return ""

    def connecter(self, adresse: str = "") -> None:
        """Ouvre le navigateur sur la page d'autorisation Google, avec l'adresse déjà remplie si elle est donnée.

        Le mot de passe se tape chez Google, jamais ici. L'ancien compte reste connecté tant que le nouveau n'a pas abouti.
        """
        if not self._connexion.acquire(blocking=False):
            raise OverDomoError("Une connexion est déjà en cours dans le navigateur.")
        try:
            from google_auth_oauthlib.flow import InstalledAppFlow

            self._annulee = False
            self._flux = InstalledAppFlow.from_client_secrets_file(str(config.secret_client()), [*IDENTITE, *SCOPES])
            identifiants = self._flux.run_local_server(
                port=0,
                timeout_seconds=300,
                success_message="OverDomo a reçu la réponse de Google. Tu peux fermer cet onglet.",
                access_type="offline",
                **({"prompt": "consent", "login_hint": adresse} if adresse else {"prompt": "select_account consent"}),
            )
            config.ecrire(self._jeton, identifiants.with_account(_adresse(identifiants.id_token)).to_json())
            self._oublier()
            self.expire = False
        except OverDomoError:
            raise
        except Warning as e:  # la case de l'Assistant n'a pas été cochée
            raise OverDomoError("Il manque une autorisation : recommence et coche toutes les cases chez Google.") from e
        except Exception as e:  # refus, délai dépassé, fichier invalide…
            if self._annulee:
                raise OverDomoError("Connexion annulée.") from e
            raise OverDomoError(f"Connexion Google non aboutie : {e}") from e
        finally:
            self._flux = None
            self._connexion.release()

    def annuler(self) -> None:
        """Abandonne la connexion en cours, par exemple après un refus affiché par Google dans le navigateur."""
        import requests

        flux = self._flux
        if flux and flux.redirect_uri:
            self._annulee = True
            try:
                requests.get(flux.redirect_uri, params={"error": "access_denied"}, timeout=3)
            except requests.RequestException:
                pass  # la réponse de Google est arrivée entre-temps

    def _oublier(self) -> None:
        """Abandonne les connexions ouvertes ; les suivantes reliront le jeton."""
        with self._acces:
            self._identite, anciennes, self._connexions = None, self._connexions, {}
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

    def _identifiants(self):
        from google.auth.exceptions import GoogleAuthError, RefreshError
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials

        with self._acces:
            if self.expire:
                raise OverDomoError(EXPIRE)
            if not self.connecte():
                raise OverDomoError("Google n'est pas encore connecté.")
            try:
                if self._identite is None:
                    self._identite = Credentials.from_authorized_user_file(str(self._jeton), SCOPES)
                if not self._identite.valid:
                    self._identite.refresh(Request())
                    config.ecrire(self._jeton, self._identite.to_json())
                return self._identite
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
