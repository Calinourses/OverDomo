"""Mises à jour depuis GitHub Releases, vérifiées par signature Ed25519.

Une version publiée contient OverDomo-Setup-X.Y.Z.exe et le même nom suivi de
.sig. La signature couvre le numéro de version et l'empreinte du fichier : un
installateur modifié, ou une ancienne version renommée, est refusé.
"""

import base64
import hashlib
import json
import os
import re
import sys
import threading
import urllib.error
import urllib.request

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from . import VERSION, OverDomoError, config

DEPOT = "Calinourses/OverDomo"
API = f"https://api.github.com/repos/{DEPOT}/releases/latest"
CLE_PUBLIQUE = "v2dZcBOHGU7DZKwlrwcz216vejbkbPqGuETgwgaXBJ4="
TAILLE_MAX = 300 * 1024 * 1024
INTERVALLE = 12 * 3600
ESSAIS = 60, 300  # GitHub injoignable au démarrage : nouvel essai après 1 min, puis 5 min


class Injoignable(OverDomoError):
    """Pas de connexion, ou GitHub en panne : à réessayer plus tard."""


def numero(version: str) -> tuple[int, ...]:
    """Pour comparer : « 2026.12.28.1534 » et sa forme publiée « 2026.1228.1534 » donnent le même numéro."""
    if not re.fullmatch(r"\d+(\.\d+){2,3}", version):
        raise OverDomoError(f"Numéro de version invalide : {version}")
    n = tuple(int(n) for n in version.split("."))
    return (n[0], *divmod(n[1], 100), n[2]) if len(n) == 3 and n[0] >= 2000 else n


def publiee(version: str) -> str:
    """Forme publiée, en trois nombres : les OverDomo jusqu'à la 1.14.0 refusent toute autre écriture."""
    annee, mois, jour, heure = numero(version)
    return f"{annee}.{mois * 100 + jour}.{heure}"


def notes(texte: str | None) -> str:
    """Nouveautés à montrer : sans la ligne de comparaison ni les titres que GitHub ajoute tout seul."""
    lignes = [ligne for ligne in (texte or "").splitlines() if not re.match(r"\*\*Full Changelog|## What's Changed", ligne)]
    return "\n".join(lignes).strip()


def message_signe(version: str, sha256: str) -> bytes:
    return f"OverDomo|{version}|{sha256}".encode()


def _ouvrir(url: str):
    requete = urllib.request.Request(url, headers={"User-Agent": "OverDomo"})
    return urllib.request.urlopen(requete, timeout=20)


class MisesAJour:
    def __init__(self):
        self.disponible = None  # {"version", "publiee", "notes", "exe", "sig", "proposer" : trouvée au démarrage}
        self._verrou = threading.Lock()
        self._arret = threading.Event()
        self._dossier = config.DOSSIER / "maj"

    def demarrer(self) -> None:
        """Nettoie les anciens téléchargements puis vérifie régulièrement."""
        for ancien in self._dossier.glob("OverDomo-Setup-*.exe"):
            try:
                ancien.unlink()
            except OSError:
                pass  # l'installateur qui vient de nous relancer se termine
        threading.Thread(target=self._surveiller, daemon=True).start()

    def arreter(self) -> None:
        self._arret.set()

    def _surveiller(self) -> None:
        for attente in (0, *ESSAIS):
            if self._arret.wait(attente):
                return
            try:
                self.verifier(proposer=True)
                break
            except Injoignable:
                continue
            except OverDomoError:
                break
        while not self._arret.wait(INTERVALLE):
            try:
                self.verifier()
            except OverDomoError:
                pass  # on réessaiera

    def verifier(self, proposer=False) -> str | None:
        """Renvoie le numéro de la nouvelle version, ou None si on est à jour."""
        try:
            with _ouvrir(API) as r:
                publication = json.load(r)
            version = publication["tag_name"].removeprefix("v")
            fichiers = {a["name"]: a["browser_download_url"] for a in publication["assets"]}
        except urllib.error.HTTPError as e:
            if e.code == 404:
                raise OverDomoError("Aucune version n'est encore publiée.") from e
            raise (Injoignable if e.code >= 500 else OverDomoError)(f"GitHub a répondu par une erreur ({e.code}).") from e
        except (OSError, ValueError, KeyError) as e:
            raise Injoignable("Impossible de rechercher les mises à jour. Vérifie la connexion Internet.") from e
        if numero(version) <= numero(VERSION):
            self.disponible = None
            return None
        nom = f"OverDomo-Setup-{version}.exe"
        if nom not in fichiers or nom + ".sig" not in fichiers:
            raise OverDomoError(f"La version {version} est incomplète sur GitHub.")
        lisible = ".".join(map(str, numero(version)))
        self.disponible = {"version": lisible, "publiee": version, "notes": notes(publication.get("body")),
                           "exe": fichiers[nom], "sig": fichiers[nom + ".sig"], "proposer": proposer}
        return lisible

    def telecharger(self):
        """Télécharge et vérifie l'installateur ; renvoie son chemin."""
        maj = self.disponible
        if not maj:
            raise OverDomoError("OverDomo est déjà à jour.")
        self._dossier.mkdir(parents=True, exist_ok=True)
        chemin = self._dossier / f"OverDomo-Setup-{maj['publiee']}.exe"
        partiel = chemin.with_suffix(".partiel")
        empreinte, taille = hashlib.sha256(), 0
        try:
            with _ouvrir(maj["sig"]) as r:
                signature = base64.b64decode(r.read(1024))
            with _ouvrir(maj["exe"]) as r, open(partiel, "wb") as f:
                while bloc := r.read(1 << 20):
                    taille += len(bloc)
                    if taille > TAILLE_MAX:
                        raise OverDomoError("Le fichier de mise à jour est anormalement gros.")
                    empreinte.update(bloc)
                    f.write(bloc)
            Ed25519PublicKey.from_public_bytes(base64.b64decode(CLE_PUBLIQUE)).verify(
                signature, message_signe(maj["publiee"], empreinte.hexdigest()))
            partiel.replace(chemin)
        except InvalidSignature as e:
            raise OverDomoError("Mise à jour refusée : sa signature n'est pas valide.") from e
        except (OSError, ValueError) as e:
            raise OverDomoError("Le téléchargement a échoué. Réessaie.") from e
        finally:
            partiel.unlink(missing_ok=True)
        return chemin

    def installer(self) -> None:
        """Lance l'installateur ; Windows demande l'accord de l'utilisateur."""
        if not getattr(sys, "frozen", False):
            raise OverDomoError("La mise à jour automatique n'existe que dans la version installée.")
        if not self._verrou.acquire(blocking=False):
            raise OverDomoError("Une mise à jour est déjà en cours.")
        try:
            chemin = self.telecharger()
            try:
                os.startfile(chemin, arguments="/SILENT /NORESTART /RELANCER")
            except OSError as e:
                raise OverDomoError("Installation annulée : Windows n'a pas reçu ton accord.") from e
        finally:
            self._verrou.release()
