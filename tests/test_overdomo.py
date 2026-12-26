import base64
import hashlib
import io
import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import MagicMock, patch

os.environ["OVERDOMO_HOME"] = tempfile.mkdtemp()

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from overdomo import OverDomoError, config, misesajour
from overdomo.assistant import Assistant, html_en_texte, phrase
from overdomo.enceintes import Enceintes
from overdomo.serveur import Application, creer_serveur


class TestAssistant(unittest.TestCase):
    def test_phrases(self):
        self.assertEqual(phrase("la lampe", "on"), "allume la lampe")
        self.assertEqual(phrase("la lampe", "off"), "éteins la lampe")
        self.assertIn("à 100 %", phrase("la lampe", "luminosite", 400))
        with self.assertRaises(OverDomoError):
            phrase("la lampe", "exploser")

    def test_html(self):
        self.assertEqual(html_en_texte(b"<style>x{}</style><p>Ok,\n <b>c'est fait</b></p>"), "Ok, c'est fait")
        self.assertEqual(html_en_texte(None), "")

    def test_non_connecte(self):
        with self.assertRaisesRegex(OverDomoError, "pas encore connecté"):
            Assistant("fr-FR").dire("allume")

    def test_envoi_en_francais_et_repli_html(self):
        with patch.object(Assistant, "_identifiants"), patch("overdomo.assistant.TextAssistant") as T:
            T.return_value.__enter__.return_value.assist.return_value = ("", b"<p>Fait</p>", b"")
            self.assertEqual(Assistant("fr-FR").dire(" allume "), "Fait")
            self.assertEqual(T.call_args.kwargs["language_code"], "fr-FR")


class TestEnceintes(unittest.TestCase):
    def setUp(self):
        self.cast = MagicMock(uuid="u1", model_name="Nest")
        self.cast.name = "Salon"
        self.cast.status = NS(volume_level=0.42, volume_muted=False)
        self.cast.media_controller.status = NS(player_state="IDLE", title=None, media_session_id=None)
        self.e = Enceintes()
        self.e._trouvee(self.cast)

    def test_liste_et_volume(self):
        self.assertEqual(self.e.lister()[0]["volume"], 42)
        self.e.commander("u1", "volume", 30)
        self.cast.set_volume.assert_called_with(0.3)

    def test_pause_sans_lecture(self):
        with self.assertRaisesRegex(OverDomoError, "Rien"):
            self.e.commander("u1", "pause")


class TestMisesAJour(unittest.TestCase):
    def preparer(self, version, signee=None, contenu=b"setup", recu=None):
        cle = Ed25519PrivateKey.generate()
        sig = cle.sign(misesajour.message_signe(signee or version, hashlib.sha256(contenu).hexdigest()))
        nom = f"OverDomo-Setup-{version}.exe"
        pages = {
            misesajour.API: json.dumps({"tag_name": "v" + version, "assets": [
                {"name": n, "browser_download_url": n} for n in (nom, nom + ".sig")]}).encode(),
            nom: recu or contenu, nom + ".sig": base64.b64encode(sig)}
        publique = base64.b64encode(cle.public_key().public_bytes_raw()).decode()
        for cible, valeur in (("_ouvrir", lambda u: io.BytesIO(pages[u])), ("CLE_PUBLIQUE", publique)):
            p = patch.object(misesajour, cible, valeur)
            p.start()
            self.addCleanup(p.stop)
        return misesajour.MisesAJour()

    def test_valide(self):
        m = self.preparer("99.0.0")
        self.assertEqual(m.verifier(), "99.0.0")
        self.assertEqual(m.telecharger().read_bytes(), b"setup")

    def test_deja_a_jour(self):
        self.assertIsNone(self.preparer("0.1.0").verifier())

    def test_fichier_modifie_ou_ancien_renomme(self):
        for options in ({"recu": b"pirate"}, {"signee": "1.0.0"}):
            m = self.preparer("99.0.1", **options)
            m.verifier()
            with self.assertRaisesRegex(OverDomoError, "signature"):
                m.telecharger()
            self.assertFalse((config.DOSSIER / "maj" / "OverDomo-Setup-99.0.1.exe").exists())


class TestServeur(unittest.TestCase):
    def setUp(self):
        self.assistant = MagicMock()
        self.assistant.connecte.return_value = True
        self.assistant.dire.return_value = "D'accord"
        self.enceintes = MagicMock()
        self.enceintes.lister.return_value = []
        self.maj, self.quitter = MagicMock(disponible=None), MagicMock()
        self.s = creer_serveur(Application(self.assistant, self.enceintes, self.maj, self.quitter), 0)
        threading.Thread(target=self.s.serve_forever, args=(0.05,), daemon=True).start()

    def tearDown(self):
        self.s.shutdown()
        self.s.server_close()
        Path(config.DOSSIER, "config.json").unlink(missing_ok=True)

    def appel(self, chemin, donnees=None, **entetes):
        r = urllib.request.Request(
            f"http://127.0.0.1:{self.s.server_address[1]}{chemin}",
            None if donnees is None else json.dumps(donnees).encode(),
            {"Content-Type": "application/json", **entetes})
        try:
            with urllib.request.urlopen(r, timeout=5) as rep:
                return rep.status, rep.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def test_page_et_appareils(self):
        self.assertEqual(self.appel("/")[0], 200)
        lampe = {"nom": "la lampe"}
        self.assertEqual(self.appel("/api/ajouter", lampe)[0], 200)
        self.assertEqual(self.appel("/api/ajouter", lampe)[0], 400)
        self.assertEqual(len(json.loads(self.appel("/api/etat")[1])["appareils"]), 1)
        self.assertEqual(self.appel("/api/appareil", {**lampe, "action": "off"})[0], 200)
        self.assistant.dire.assert_called_with("éteins la lampe")
        self.appel("/api/retirer", lampe)
        self.assertEqual(config.charger()["appareils"], [])

    def test_radio(self):
        self.appel("/api/enceinte", {"id": "u1", "action": "radio", "valeur": "FIP"})
        self.assertIn("fip", self.enceintes.commander.call_args.args[2]["url"])

    def test_maj_et_quitter(self):
        self.maj.disponible = {"version": "9.0.0"}
        self.assertEqual(json.loads(self.appel("/api/etat")[1])["maj"], "9.0.0")
        self.maj.installer.side_effect = OverDomoError("annulée")
        self.assertEqual(self.appel("/api/maj/installer", {})[0], 400)
        self.quitter.assert_not_called()
        self.maj.installer.side_effect = None
        self.appel("/api/maj/installer", {})
        self.quitter.assert_called_once()

    def test_securite_et_erreurs(self):
        self.assertEqual(self.appel("/api/etat", Host="pirate.example")[0], 403)
        self.assertEqual(self.appel("/api/dire", {"texte": "x"}, **{"Content-Type": "text/plain"})[0], 415)
        self.assistant.dire.assert_not_called()
        self.assertEqual(self.appel("/api/dire", {})[0], 404)
        self.assertEqual(self.appel("/api/dire", [1])[0], 400)


if __name__ == "__main__":
    unittest.main()
