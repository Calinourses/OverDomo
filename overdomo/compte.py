"""Connexion à un compte Google, dans le navigateur ; le mot de passe n'est jamais vu d'OverDomo."""

import base64
import json
import threading

from . import OverDomoError, config

EXPIRE = "L'autorisation Google a expiré : reconnecte ce compte."
IDENTITE = ["openid", "https://www.googleapis.com/auth/userinfo.email"]  # demandés à la connexion, pour montrer le compte


def _adresse(jeton_identite: str | None) -> str:
    """Adresse e-mail contenue dans la réponse de Google ; vide si elle est illisible."""
    try:
        contenu = jeton_identite.split(".")[1]
        return json.loads(base64.urlsafe_b64decode(contenu + "=" * (-len(contenu) % 4)))["email"]
    except (AttributeError, IndexError, KeyError, ValueError):
        return ""


class Compte:
    def __init__(self, jeton: str, droits: list[str]):
        self._droits, self._jeton = droits, config.DOSSIER / jeton
        self._acces = threading.Lock()  # une seule lecture ou un seul renouvellement du jeton à la fois
        self._connexion = threading.Lock()
        self._flux, self._annulee = None, False  # connexion en attente dans le navigateur
        self._identite = self._accordes = None  # lus dans le jeton à la première demande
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
        """Adresse du compte Google choisi, même à reconnecter ; vide si elle n'est pas connue."""
        try:
            return json.loads(self._jeton.read_text("utf-8")).get("account", "")
        except (OSError, ValueError):
            return ""

    def permet(self, droits: list[str] | None = None) -> bool:
        """Vrai si le compte a accordé ces droits ; par défaut, tous ceux qu'OverDomo lui demande aujourd'hui."""
        if self._accordes is None:
            try:
                accordes = json.loads(self._jeton.read_text("utf-8")).get("scopes")
            except (OSError, ValueError):
                return False
            self._accordes = set(self._droits if accordes is None else accordes)
        return self._accordes.issuperset(droits or self._droits)

    def connecter(self, adresse: str = "") -> None:
        """Ouvre le navigateur sur la page d'autorisation Google, avec l'adresse déjà remplie si elle est donnée.

        Le mot de passe se tape chez Google, jamais ici. L'ancien compte reste connecté tant que le nouveau n'a pas abouti.
        """
        if not self._connexion.acquire(blocking=False):
            raise OverDomoError("Une connexion est déjà en cours dans le navigateur.")
        try:
            from google_auth_oauthlib.flow import InstalledAppFlow

            self._annulee = False
            self._flux = InstalledAppFlow.from_client_secrets_file(str(config.secret_client()), [*IDENTITE, *self._droits])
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
        except Warning as e:  # une case n'a pas été cochée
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
        """Le jeton sera relu à la prochaine demande."""
        with self._acces:
            self._identite = self._accordes = None

    def entete(self) -> dict:
        """Preuve d'identité à joindre à une demande."""
        return {"Authorization": f"Bearer {self._identifiants().token}"}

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
                    # Seulement les droits déjà accordés : en demander un de plus ferait refuser le jeton.
                    accordes = [d for d in self._droits if self.permet([d])]
                    self._identite = Credentials.from_authorized_user_file(str(self._jeton), accordes)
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
