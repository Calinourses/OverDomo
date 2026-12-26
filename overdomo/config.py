"""Réglages, conservés dans le dossier personnel (jamais dans le projet)."""

import json
import os
from pathlib import Path

from . import OverDomoError

DOSSIER = Path(os.environ.get("OVERDOMO_HOME") or Path.home() / ".overdomo")
PROJET = Path(__file__).resolve().parent.parent
_RF = "https://icecast.radiofrance.fr/"

DEFAUT = {
    "langue": "fr-FR",
    "theme": "Iron Man",
    # nom : tel qu'on le dirait à l'Assistant, article compris.
    "appareils": [],
    "radios": [
        {"nom": "France Inter", "url": _RF + "franceinter-midfi.mp3"},
        {"nom": "France Info", "url": _RF + "franceinfo-midfi.mp3"},
        {"nom": "FIP", "url": _RF + "fip-midfi.mp3"},
        {"nom": "France Musique", "url": _RF + "francemusique-midfi.mp3"},
    ],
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


def ajouter_appareil(nom: str, variable: bool) -> None:
    nom, config = nom.strip(), charger()
    if not nom:
        raise OverDomoError("Donne un nom à l'appareil.")
    if any(a["nom"].lower() == nom.lower() for a in config["appareils"]):
        raise OverDomoError(f"« {nom} » existe déjà.")
    config["appareils"].append({"nom": nom, "variable": variable})
    enregistrer(config)


def retirer_appareil(nom: str) -> None:
    config = charger()
    config["appareils"] = [a for a in config["appareils"] if a["nom"] != nom]
    enregistrer(config)


def secret_client() -> Path:
    """Fichier OAuth téléchargé depuis la console Google Cloud."""
    for dossier in (DOSSIER, PROJET):
        trouves = sorted(dossier.glob("client_secret*.json"))
        if trouves:
            return trouves[0]
    raise OverDomoError(
        f"Fichier client_secret….json introuvable. Dépose-le dans {DOSSIER} (voir README.md)."
    )
