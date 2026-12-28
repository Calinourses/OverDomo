"""Compile OverDomo.exe puis son installateur signé, dans dist/.

  Compiler.bat             compile
  Compiler.bat --publier --notes "Ce qui change"   compile puis publie la version sur GitHub
"""

import argparse
import base64
import hashlib
import os
import shutil
import subprocess
import sys
from pathlib import Path

from cryptography.hazmat.primitives import serialization as ser
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

PROJET = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJET))
from overdomo import VERSION, misesajour  # noqa: E402

DEV = Path(os.environ.get("OVERDOMO_DEV") or Path.home() / ".overdomo-dev")
CLE = DEV / "cle_signature.pem"


def cle_privee() -> Ed25519PrivateKey:
    if not CLE.exists():
        sys.exit(f"Clé de signature introuvable : {CLE}. Restaure ta sauvegarde.")
    cle = ser.load_pem_private_key(CLE.read_bytes(), None)
    publique = cle.public_key().public_bytes(ser.Encoding.Raw, ser.PublicFormat.Raw)
    if base64.b64encode(publique).decode() != misesajour.CLE_PUBLIQUE:
        sys.exit("La clé de signature ne correspond pas à celle du programme.")
    return cle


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
    misesajour.numero(VERSION)
    cle, compilateur = cle_privee(), iscc()

    travail = DEV / "build"
    source = travail / "exe" / "OverDomo"
    if not args.garder_exe:
        subprocess.run([
            sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--windowed", "--log-level=WARN",
            "--name=OverDomo", f"--icon={PROJET / 'overdomo/icone.ico'}",
            f"--add-data={PROJET / 'overdomo/icone.ico'}{os.pathsep}overdomo", "--collect-data=customtkinter",
            "--collect-submodules=zeroconf", f"--paths={PROJET}",
            f"--distpath={travail / 'exe'}", f"--workpath={travail / 'tmp'}", f"--specpath={travail}",
            str(PROJET / "overdomo.pyw")], check=True)

    sortie = travail / "essai" if args.essai else PROJET / "dist"
    # Assemblé en local, puis copié : le projet peut être sur un lecteur réseau.
    local = travail / "setup"
    subprocess.run([str(compilateur), "/Qp", f"/DVersion={VERSION}", f"/DSource={source}", f"/DSortie={local}",
                    *(["/DEssai"] if args.essai else []), str(PROJET / "outils/installateur.iss")], check=True)
    sortie.mkdir(parents=True, exist_ok=True)
    setup = Path(shutil.copy2(local / f"OverDomo-Setup-{VERSION}.exe", sortie))
    empreinte = hashlib.sha256(setup.read_bytes()).hexdigest()
    signature = setup.with_name(setup.name + ".sig")
    signature.write_bytes(base64.b64encode(cle.sign(misesajour.message_signe(VERSION, empreinte))))
    print(f"Installateur prêt : {setup} ({setup.stat().st_size / 1e6:.0f} Mo)")

    if args.publier:
        subprocess.run(["gh", "release", "create", f"v{VERSION}", str(setup), str(signature),
                        "--repo", misesajour.DEPOT, "--title", f"OverDomo {VERSION}", "--notes", args.notes], check=True)


if __name__ == "__main__":
    main()
