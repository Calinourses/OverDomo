"""Réglages, conservés dans le dossier personnel (jamais dans le projet)."""

import json
import os
from pathlib import Path

from . import OverDomoError

DOSSIER = Path(os.environ.get("OVERDOMO_HOME") or Path.home() / ".overdomo")
PROJET = Path(__file__).resolve().parent.parent

DEFAUT = {
    "langue": "fr-FR",
    "theme": "Iron Man",
    # Rempli par l'import depuis Google Home : nom, piece, type, hors_ligne.
    "appareils": [],
    # Nombre d'appareils annoncé par Google, pour repérer les nouveaux.
    "comptes": {},
    # Radios, podcasts, artistes et titres marqués d'une étoile.
    "favoris": [],
    # Service qui joue la musique.
    "service": "YouTube Music",
    # Où écouter : dernière enceinte choisie, ou « pc », avec la sortie audio et le volume de ce PC.
    "enceinte": None,
    "pc": {},
}


def ecrire(chemin: Path, texte: str) -> None:
    """Écriture atomique : une coupure ne laisse pas de fichier tronqué."""
    chemin.parent.mkdir(parents=True, exist_ok=True)
    temporaire = chemin.with_suffix(".tmp")
    temporaire.write_text(texte, encoding="utf-8")
    temporaire.replace(chemin)


def charger() -> dict:
    chemin = DOSSIER / "config.json"
    if not chemin.exists():
        return json.loads(json.dumps(DEFAUT))
    try:
        return {**DEFAUT, **json.loads(chemin.read_text(encoding="utf-8"))}
    except ValueError as e:
        raise OverDomoError(f"Le fichier {chemin} est mal formé : {e}") from e


def enregistrer(config: dict) -> None:
    ecrire(DOSSIER / "config.json", json.dumps(config, ensure_ascii=False, indent=2))


def charger_playlist() -> dict:
    """Dernière composition de « Ma playlist », et les chanteurs qu'elle suit."""
    try:
        return json.loads((DOSSIER / "playlist.json").read_text("utf-8"))
    except (OSError, ValueError):
        return {"chanteurs": [], "titres": []}


def enregistrer_playlist(chanteurs: list[int], titres: list[dict]) -> None:
    ecrire(DOSSIER / "playlist.json", json.dumps({"chanteurs": chanteurs, "titres": titres}, ensure_ascii=False))


def projet_google() -> str:
    """À ajouter à l'adresse d'une page de Google Cloud pour y ouvrir le projet du client OAuth ; vide s'il est inconnu."""
    try:
        return f"?project={json.loads(secret_client().read_text('utf-8'))['installed']['project_id']}"
    except (OverDomoError, OSError, ValueError, KeyError):
        return ""


def secret_client() -> Path:
    """Fichier OAuth téléchargé depuis la console Google Cloud."""
    for dossier in (DOSSIER, PROJET):
        trouves = sorted(dossier.glob("client_secret*.json"))
        if trouves:
            return trouves[0]
    raise OverDomoError(
        f"Fichier client_secret….json introuvable. Dépose-le dans {DOSSIER} (voir README.md)."
    )
