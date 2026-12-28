"""Compile OverDomo.exe puis son installateur signé, dans dist/.

  Compiler.bat             compile
  Compiler.bat --publier --notes "Ce qui change"   compile puis publie la version sur GitHub

La version est la date de fabrication (2026.12.28.1534), écrite dans overdomo/__init__.py. Sur GitHub, elle
s'écrit en trois nombres (2026.1228.1534) : voir misesajour.publiee.
"""

import argparse
import base64
import hashlib
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from cryptography.hazmat.primitives import serialization as ser
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

PROJET = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJET))
import overdomo  # noqa: E402
from overdomo import misesajour  # noqa: E402

DEV = Path(os.environ.get("OVERDOMO_DEV") or Path.home() / ".overdomo-dev")
CLE = DEV / "cle_signature.pem"
FICHE = PROJET / "overdomo/__init__.py"


def cle_privee() -> Ed25519PrivateKey:
    if not CLE.exists():
        sys.exit(f"Clé de signature introuvable : {CLE}. Restaure ta sauvegarde.")
    cle = ser.load_pem_private_key(CLE.read_bytes(), None)
    publique = cle.public_key().public_bytes(ser.Encoding.Raw, ser.PublicFormat.Raw)
    if base64.b64encode(publique).decode() != misesajour.CLE_PUBLIQUE:
        sys.exit("La clé de signature ne correspond pas à celle du programme.")
    return cle


def dater() -> None:
    """La version devient la date et l'heure de maintenant."""
    d = datetime.now()
    overdomo.VERSION = f"{d.year}.{d.month}.{d.day}.{d.hour * 100 + d.minute}"
    texte = FICHE.read_bytes()
    FICHE.write_bytes(re.sub(rb'(?m)^VERSION = "[^"]*"', f'VERSION = "{overdomo.VERSION}"'.encode(), texte, count=1))


def git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(PROJET), *args])


def iscc() -> Path:
    for base in ("LOCALAPPDATA", "ProgramFiles(x86)", "ProgramFiles"):
        dossier = Path(os.environ.get(base, ""))
        for p in (dossier / "Programs/Inno Setup 6/ISCC.exe", dossier / "Inno Setup 6/ISCC.exe"):
            if p.exists():
                return p
    sys.exit("Inno Setup 6 est requis : winget install JRSoftware.InnoSetup")


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--publier", action="store_true", help="publier sur GitHub après compilation")
    p.add_argument("--notes", default="", help="nouveautés, montrées par OverDomo quand il propose la mise à jour")
    p.add_argument("--essai", action="store_true", help="installateur de test, sans droits administrateur")
    p.add_argument("--garder-exe", action="store_true", help="réutiliser l'exécutable déjà compilé")
    args = p.parse_args()
    if args.essai and args.publier:
        p.error("une version d'essai ne se publie pas")
    if args.publier and not args.notes.strip():
        p.error("--publier demande --notes \"Ce qui change\"")
    cle, compilateur = cle_privee(), iscc()
    if not (args.essai or args.garder_exe):
        dater()
    version = overdomo.VERSION
    publiee = version if args.essai else misesajour.publiee(version)

    travail = DEV / "build"
    source = travail / "exe" / "OverDomo"
    if not args.garder_exe:
        subprocess.run([
            sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--windowed", "--log-level=WARN",
            "--name=OverDomo", f"--icon={PROJET / 'overdomo/icone.ico'}",
            f"--add-data={PROJET / 'overdomo/icone.ico'}{os.pathsep}overdomo", "--collect-data=customtkinter",
            "--collect-submodules=zeroconf", "--collect-submodules=winrt",
            "--collect-submodules=webview2", "--collect-binaries=webview2", f"--paths={PROJET}",
            f"--distpath={travail / 'exe'}", f"--workpath={travail / 'tmp'}", f"--specpath={travail}",
            str(PROJET / "overdomo.pyw")], check=True)

    sortie = travail / "essai" if args.essai else PROJET / "dist"
    # Assemblé en local, puis copié : le projet peut être sur un lecteur réseau.
    local = travail / "setup"
    subprocess.run([str(compilateur), "/Qp", f"/DVersion={version}", f"/DPubliee={publiee}", f"/DSource={source}",
                    f"/DSortie={local}", *(["/DEssai"] if args.essai else []), str(PROJET / "outils/installateur.iss")], check=True)
    sortie.mkdir(parents=True, exist_ok=True)
    setup = Path(shutil.copy2(local / f"OverDomo-Setup-{publiee}.exe", sortie))
    empreinte = hashlib.sha256(setup.read_bytes()).hexdigest()
    signature = setup.with_name(setup.name + ".sig")
    signature.write_bytes(base64.b64encode(cle.sign(misesajour.message_signe(publiee, empreinte))))
    print(f"Installateur prêt : {setup} ({setup.stat().st_size / 1e6:.0f} Mo)")

    if args.publier:
        if git("diff", "--quiet", "HEAD", "--", str(FICHE)).returncode:
            git("commit", "-q", "-m", f"Version {version}", "--", str(FICHE)).check_returncode()
        git("push", "-q").check_returncode()
        subprocess.run(["gh", "release", "create", f"v{publiee}", str(setup), str(signature),
                        "--repo", misesajour.DEPOT, "--title", f"OverDomo {version}", "--notes", args.notes], check=True)


if __name__ == "__main__":
    main()
