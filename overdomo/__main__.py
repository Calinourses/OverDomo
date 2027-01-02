import argparse
import ctypes
import sys
import threading
import time

from . import OverDomoError, config
from .assistant import SCOPES, Assistant
from .collection import DROITS, Collection
from .enceintes import Enceintes
from .misesajour import MisesAJour
from .ordinateur import Ordinateur
from .youtube import YouTube

WM_CLOSE, SW_RESTORE = 0x0010, 9
IDENTITE = "Calinourses.OverDomo"  # la même que celle des raccourcis (installateur.iss)


def fenetre_ouverte() -> int:
    # La classe distingue notre fenêtre d'un dossier « OverDomo » de l'Explorateur.
    chercher = ctypes.windll.user32.FindWindowW
    chercher.restype = ctypes.c_void_p
    return chercher("TkTopLevel", "OverDomo") or 0


def quitter() -> None:
    fenetre = fenetre_ouverte()
    if fenetre:
        ctypes.windll.user32.PostMessageW(ctypes.c_void_p(fenetre), WM_CLOSE, 0, 0)
        time.sleep(2)  # laisse le programme libérer ses fichiers


def compte_musique(langue: str) -> Assistant:
    """Le compte des enceintes et des playlists. Avant, chacun avait le sien : celui des playlists est gardé."""
    jeton, ancien = config.DOSSIER / "token_youtube.json", config.DOSSIER / "token_enceintes.json"
    if jeton.exists():
        ancien.unlink(missing_ok=True)
    elif ancien.exists():
        ancien.replace(jeton)
    return Assistant(langue, jeton.name, [*SCOPES, *DROITS])


def ouvrir(assistant: Assistant) -> None:
    fenetre = fenetre_ouverte()
    if fenetre:
        ctypes.windll.user32.ShowWindow(ctypes.c_void_p(fenetre), SW_RESTORE)
        ctypes.windll.user32.SetForegroundWindow(ctypes.c_void_p(fenetre))
        return
    # Sans identité propre, la barre des tâches peut garder l'icône d'une ancienne version.
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(IDENTITE)
    from .fenetre import Fenetre

    son = compte_musique(assistant.langue)
    for google in (assistant, son):
        threading.Thread(target=google.prechauffer, daemon=True).start()
    enceintes, pc, maj = Enceintes(), Ordinateur(config.charger()["pc"], YouTube(config.DOSSIER / "youtube")), MisesAJour()
    # Sa propre page : la musique du PC continue pendant un envoi.
    collection = Collection(son, YouTube(config.DOSSIER / "youtube"))
    fenetre = Fenetre(assistant, enceintes, pc, maj, collection)
    enceintes.demarrer()
    maj.demarrer()
    try:
        fenetre.mainloop()
    finally:
        maj.arreter()
        pc.arreter()
        enceintes.arreter()
        assistant.fermer()
        son.fermer()


def main() -> None:
    p = argparse.ArgumentParser(prog="overdomo", description="Pilote la maison via Google.")
    sous = p.add_subparsers(dest="commande")
    sous.add_parser("ouvrir", help="ouvrir la fenêtre (par défaut)")
    sous.add_parser("quitter", help="fermer OverDomo s'il est ouvert")
    sous.add_parser("connexion", help="autoriser l'accès à Google")
    sous.add_parser("dire", help="envoyer une commande").add_argument("texte", nargs="+")
    sous.add_parser("enceintes", help="chercher les enceintes du réseau")
    args = p.parse_args()

    if args.commande == "quitter":
        return quitter()
    config.DOSSIER.mkdir(parents=True, exist_ok=True)
    assistant = Assistant(config.charger()["langue"])
    if args.commande == "connexion":
        assistant.connecter()
        print("Google est connecté.")
    elif args.commande == "dire":
        print(assistant.dire(" ".join(args.texte)) or "Google n'a pas répondu : rien ne confirme la commande.")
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
        ouvrir(assistant)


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
