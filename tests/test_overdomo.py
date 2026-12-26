import base64
import hashlib
import io
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import MagicMock, patch

os.environ["OVERDOMO_HOME"] = tempfile.mkdtemp()

import customtkinter as ctk
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from overdomo import OverDomoError, config, misesajour
from overdomo.assistant import Assistant, html_en_texte, phrase
from overdomo.enceintes import Enceintes
from overdomo.fenetre import Fenetre
from overdomo.themes import THEMES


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


class TestFenetre(unittest.TestCase):
    def setUp(self):
        self.assistant, self.enceintes, self.maj = MagicMock(), MagicMock(), MagicMock(disponible=None)
        self.assistant.connecte.return_value = True
        self.assistant.dire.return_value = "D'accord"
        self.enceintes.lister.return_value = [{
            "id": "u1", "nom": "Salon", "modele": "Nest", "pret": True, "volume": 42, "muet": True,
            "etat": "PAUSED", "titre": "Morceau"}]
        self.f = Fenetre(self.assistant, self.enceintes, self.maj)
        self.f.withdraw()

    def tearDown(self):
        if self.f._ouverte():
            self.f.destroy()
        Path(config.DOSSIER, "config.json").unlink(missing_ok=True)

    def attendre(self, condition):
        fin = time.time() + 5
        while not condition():
            self.assertLess(time.time(), fin, "délai dépassé")
            self.f.update()
            time.sleep(0.01)

    def boutons(self, parent):
        for e in parent.winfo_children():
            if isinstance(e, ctk.CTkButton):
                yield e.cget("text"), e
            yield from self.boutons(e)

    def test_appareil(self):
        self.f.e_nom.insert(0, "la lampe")
        self.f.b_ajouter.invoke()
        self.assertEqual(config.charger()["appareils"], [{"nom": "la lampe", "variable": False}])
        dict(self.boutons(self.f.c_appareils))["Éteindre"].invoke()
        self.attendre(lambda: self.f.message.cget("text") == "D'accord")
        self.assistant.dire.assert_called_once_with("éteins la lampe")
        self.f.e_nom.insert(0, "La Lampe")
        self.f.b_ajouter.invoke()
        self.assertIn("existe déjà", self.f.message.cget("text"))
        dict(self.boutons(self.f.c_appareils))["Retirer"].invoke()
        self.assertEqual(config.charger()["appareils"], [])

    def test_enceinte(self):
        l = self.f._lignes["u1"]
        self.assertEqual(l["volume"].get(), 42)
        for bouton, attendu in (("pause", ("u1", "lecture", None)), ("muet", ("u1", "muet", False))):
            l[bouton].invoke()
            self.attendre(lambda: self.enceintes.commander.called)
            self.enceintes.commander.assert_called_with(*attendu)
            self.enceintes.commander.reset_mock()
        l["radio"].set("FIP")
        l["lancer"].invoke()
        self.attendre(lambda: self.enceintes.commander.called)
        self.assertIn("fip", self.enceintes.commander.call_args.args[2]["url"])

    def test_volume_envoye_une_fois(self):
        curseur = self.f._lignes["u1"]["volume"]
        for v in (50, 60, 70):
            curseur.set(v)
            curseur._bouge(v)
        self.attendre(lambda: self.enceintes.commander.called)
        self.enceintes.commander.assert_called_once_with("u1", "volume", 70)
        self.assertEqual(curseur.get(), 70)

    def test_erreur_affichee(self):
        self.assistant.dire.side_effect = OverDomoError("panne")
        self.f.b_envoyer.invoke()
        self.attendre(lambda: self.f.message.cget("text") == "panne")
        self.assertEqual(self.f.b_envoyer.cget("state"), "normal")

    def test_tous_les_themes(self):
        self.assertEqual(len(THEMES), 12)
        for nom, theme in THEMES.items():
            self.f._changer_theme(nom)
            self.attendre(lambda: self.f.cget("fg_color") == theme.fond)
            self.assertIn("u1", self.f._lignes)
        self.assertEqual(config.charger()["theme"], "Deadpool")

    def test_mise_a_jour_ferme_la_fenetre(self):
        self.maj.disponible = {"version": "9.0.0"}
        self.maj.installer.side_effect = OverDomoError("annulée")
        self.f.b_maj.invoke()
        self.attendre(lambda: self.f.message.cget("text") == "annulée")
        self.maj.installer.side_effect = None
        self.f.b_maj.invoke()
        fin = time.time() + 5
        while self.f._ouverte() and time.time() < fin:
            self.f.update()
        self.assertFalse(self.f._ouverte())


if __name__ == "__main__":
    unittest.main()
