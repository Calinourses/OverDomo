"""Page « Système » : démarrage avec Windows et désinstallation."""

import os
import sys
import winreg
from pathlib import Path

from . import OverDomoError

NOM = "OverDomo"
RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"
# Accord de Windows (Paramètres > Applications > Démarrage, Gestionnaire des tâches) : premier octet impair = refusé
ACCORD = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"
DESINSTALLEUR = Path(sys.executable).with_name("unins000.exe")


def installe() -> bool:
    """Posé par l'installateur ; sinon, lancé depuis le code source."""
    return bool(getattr(sys, "frozen", False)) and DESINSTALLEUR.is_file()


def avec_windows() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN) as k:
            winreg.QueryValueEx(k, NOM)
    except OSError:
        return False
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, ACCORD) as k:
            accord = winreg.QueryValueEx(k, NOM)[0]
    except OSError:
        return True
    return not accord or not accord[0] & 1


def demarrer_avec_windows(oui: bool) -> None:
    try:
        for cle in (RUN, ACCORD):
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, cle, 0, winreg.KEY_SET_VALUE) as k:
                    winreg.DeleteValue(k, NOM)
            except FileNotFoundError:
                pass
        if oui:
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN) as k:
                winreg.SetValueEx(k, NOM, 0, winreg.REG_SZ, f'"{sys.executable}"')
    except OSError as e:
        raise OverDomoError(f"Démarrage avec Windows non changé : {e}") from e


def desinstaller() -> None:
    """Lance le désinstalleur (Windows demande l'accord), qui attend la fermeture du programme."""
    try:
        os.startfile(DESINSTALLEUR, "runas", f"/SILENT /NORESTART /CONFIRME=1 /ATTENDRE={os.getpid()}")
    except OSError as e:
        raise OverDomoError("OverDomo n'est pas désinstallé : Windows n'a pas reçu ton accord." if e.winerror == 1223
                            else f"OverDomo n'est pas désinstallé : {e}") from e
    try:
        demarrer_avec_windows(False)
    except OverDomoError:
        pass  # le désinstalleur le retire aussi
