"""OverDomo : pilotage de la maison via Google Assistant et Cast."""

VERSION = "2027.1.2.512"  # date de fabrication, écrite par outils/compiler.py


class OverDomoError(Exception):
    """Erreur dont le message est destiné à l'utilisateur."""
