import argparse
import ctypes
import json
import sys
import threading
import time
import urllib.request
import webbrowser

from . import OverDomoError, config
from .assistant import Assistant
from .enceintes import Enceintes
from .misesajour import MisesAJour
from .serveur import Application, creer_serveur

PORTS = range(8791, 8800)


def instance_ouverte() -> str | None:
    """Adresse d'un OverDomo déjà lancé, s'il y en a un."""
    for port in PORTS:
        adresse = f"http://127.0.0.1:{port}"
        try:
            with urllib.request.urlopen(adresse + "/api/etat", timeout=1) as r:
                if json.load(r).get("application") == "OverDomo":
                    return adresse
        except (OSError, ValueError, AttributeError):
            pass
    return None


def quitter_instance() -> None:
    adresse = instance_ouverte()
    if adresse:
        requete = urllib.request.Request(
            adresse + "/api/quitter", b"{}", {"Content-Type": "application/json"})
        urllib.request.urlopen(requete, timeout=5).close()
        time.sleep(2)  # laisse le programme libérer ses fichiers


def ouvrir_interface(assistant: Assistant, navigateur: bool) -> None:
    adresse = instance_ouverte()
    if adresse:
        if navigateur:
            webbrowser.open(adresse)
        return
    enceintes, maj = Enceintes(), MisesAJour()
    app = Application(assistant, enceintes, maj,
                      lambda: threading.Thread(target=serveur.shutdown).start())
    for port in PORTS:
        try:
            serveur = creer_serveur(app, port)
            break
        except OSError:
            continue
    else:
        raise OverDomoError("Aucun port libre pour ouvrir OverDomo.")
    enceintes.demarrer()
    maj.demarrer()
    adresse = f"http://127.0.0.1:{port}"
    print(f"OverDomo : {adresse}   (Ctrl+C pour quitter)", flush=True)
    if navigateur:
        webbrowser.open(adresse)
    try:
        serveur.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        serveur.server_close()
        maj.arreter()
        enceintes.arreter()


def main() -> None:
    p = argparse.ArgumentParser(prog="overdomo", description="Pilote la maison via Google.")
    sous = p.add_subparsers(dest="commande")
    ouvrir = sous.add_parser("ouvrir", help="ouvrir l'interface (par défaut)")
    ouvrir.add_argument("--sans-navigateur", action="store_true")
    sous.add_parser("quitter", help="fermer OverDomo s'il est ouvert")
    sous.add_parser("connexion", help="autoriser l'accès à Google")
    sous.add_parser("dire", help="envoyer une commande").add_argument("texte", nargs="+")
    sous.add_parser("enceintes", help="chercher les enceintes du réseau")
    args = p.parse_args(sys.argv[1:] or ["ouvrir"])

    if args.commande == "quitter":
        return quitter_instance()
    config.DOSSIER.mkdir(parents=True, exist_ok=True)
    assistant = Assistant(config.charger()["langue"])
    if args.commande == "connexion":
        assistant.connecter()
        print("Google est connecté.")
    elif args.commande == "dire":
        print(assistant.dire(" ".join(args.texte)) or "Commande envoyée (Google n'a pas renvoyé de texte).")
    elif args.commande == "enceintes":
        enceintes = Enceintes()
        enceintes.demarrer()
        time.sleep(6)
        trouvees = enceintes.lister()
        for e in trouvees:
            print(f"- {e['nom']} ({e['modele']}), volume {e['volume']} %" if e["pret"]
                  else f"- {e['nom']} ({e['modele']}), ne répond pas")
        if not trouvees:
            print("Aucune enceinte trouvée sur ce réseau.")
        enceintes.arreter()
    else:
        ouvrir_interface(assistant, not args.sans_navigateur)


def lancer() -> None:
    try:
        main()
    except OverDomoError as erreur:
        if getattr(sys, "frozen", False):  # pas de console : message dans une fenêtre
            ctypes.windll.user32.MessageBoxW(None, str(erreur), "OverDomo", 0x10)
            sys.exit(1)
        sys.exit(str(erreur))


if __name__ == "__main__":
    lancer()
