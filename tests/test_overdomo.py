import base64
import hashlib
import io
import json
import os
import tempfile
import math
import colorsys
import time
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import MagicMock, patch

os.environ["OVERDOMO_HOME"] = tempfile.mkdtemp()

import customtkinter as ctk
from PIL import Image
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from google.auth.exceptions import RefreshError

from overdomo import OverDomoError, config, misesajour
from overdomo import appareils as ap
from overdomo import ecoute
from overdomo.dessin import Bouton, Tuile
from overdomo.assistant import Assistant, html_en_texte
from overdomo.enceintes import Enceintes
from overdomo.fenetre import Fenetre
from overdomo.themes import THEMES


class TestAssistant(unittest.TestCase):
    def test_html(self):
        self.assertEqual(html_en_texte(b"<style>x{}</style><p>Ok,\n <b>c'est fait</b></p>"), "Ok, c'est fait")
        self.assertEqual(html_en_texte(None), "")

    def test_non_connecte(self):
        with self.assertRaisesRegex(OverDomoError, "pas encore connecté"):
            Assistant("fr-FR").dire("allume")

    def test_expiration_puis_reconnexion(self):
        a = Assistant("fr-FR")
        config.ecrire(a._jeton, json.dumps({"client_id": "x", "client_secret": "x", "refresh_token": "x"}))
        self.addCleanup(a._jeton.unlink, missing_ok=True)
        cible = "overdomo.assistant.Credentials.refresh"
        with patch(cible, side_effect=RefreshError("panne", retryable=True)), self.assertRaisesRegex(OverDomoError, "Réessaie"):
            a.dire("allume")
        self.assertTrue(a.connecte())
        with patch(cible, side_effect=RefreshError("invalid_grant")), self.assertRaisesRegex(OverDomoError, "expiré"):
            a.dire("allume")
        self.assertFalse(a.connecte())
        with patch.object(config, "secret_client"), patch("overdomo.assistant.InstalledAppFlow") as flux:
            flux.from_client_secrets_file.return_value.run_local_server.return_value.to_json.return_value = "{}"
            a.connecter()
        self.assertTrue(a.connecte())

    def test_envoi_en_francais_et_repli_html(self):
        with patch.object(Assistant, "_identifiants"), patch("overdomo.assistant.TextAssistant") as T:
            T.return_value.__enter__.return_value.assist.return_value = ("", b"<p>Fait</p>", b"")
            self.assertEqual(Assistant("fr-FR").dire(" allume "), "Fait")
            self.assertEqual(T.call_args.kwargs["language_code"], "fr-FR")


def tuile(icone, nom, etat="Éteinte"):
    return f'<mat-icon class="x"> {icone} </mat-icon><p class="title">{nom}</p><p class="subtitle"><span>{etat}</span></p>'


PAGE = ("<h2>Bureau</h2>" + tuile("speaker", "Enceinte bureau", "") + tuile("lightbulb", "Bureau")
        + "<h2>Salon</h2><mat-icon>light_group</mat-icon><p class='title'>Salon Lights</p>"
        "<mat-icon>keyboard_arrow_up</mat-icon>" + tuile("lightbulb", "Divan") + tuile("lightbulb", "Lit", "Hors connexion")
        + tuile("lightbulb", "lit") + tuile("ac_unit", "Clim", "Activé") + tuile("outlet", "Sapin", "Activé") + tuile("tv", "Télé", ""))


class TestAppareils(unittest.TestCase):
    def test_import(self):
        l = ap.lire_page(PAGE)
        self.assertEqual([(a["piece"], a["nom"], a["type"]) for a in l], [
            ("Bureau", "Enceinte bureau", ap.ENCEINTE), ("Bureau", "Bureau", ap.LUMIERE), ("Salon", "Divan", ap.LUMIERE),
            ("Salon", "lit", ap.LUMIERE), ("Salon", "Clim", ap.CLIM), ("Salon", "Sapin", ap.PRISE), ("Salon", "Télé", ap.TELE)])
        self.assertFalse(any(a["hors_ligne"] for a in l))
        self.assertEqual(ap.nom_parle(l[1], {"Bureau", "Salon"}), "la lumière Bureau")
        with self.assertRaisesRegex(OverDomoError, "Salon Lights"):
            ap.lire_page(PAGE.replace("arrow_up", "arrow_down"))
        with self.assertRaisesRegex(OverDomoError, "Aucun"):
            ap.lire_page("<p>rien</p>")

    def test_phrases(self):
        self.assertEqual(ap.phrase("Divan", "off"), "éteins Divan")
        self.assertEqual(ap.phrase("Clim", "temperature", 22.5), "règle Clim sur 22,5 degrés")
        self.assertEqual(ap.phrase("Clim", "temperature", 21.0), "règle Clim sur 21 degrés")

    def test_compter(self):
        """Réponses réelles de Google, noms changés."""
        for reponse, attendu in (
            ("7 appareils sont allumés. 26 appareils sont éteints, Je ne trouve pas Scène du soir 1, Télé A ou Télé B pour "
             "l'instant. Et Excusez-moi, 9 lumières ne sont pas disponibles actuellement.", 45),
            ("24 lumières sont éteintes", 24), ("6 prises connectées sont allumées.", 6),
            ("Lit bas et Divan sont allumés. Et 22 lumières sont éteintes", 24),
            ("Clim A est allumé. Et Clim B et Clim C sont éteints", 3),
            ("Prise 4, Prise 2, Prise 3 et Prise 1 sont allumés.", 4), ("Prise 1 est allumé.", 1),
            ("Une lumière est allumée. Et 23 lumières sont éteintes", 24),
            ("", None), ("Malheureusement, cet appareil n'a pas encore été configuré.", None)):
            self.assertEqual(ap.compter(reponse), attendu, reponse)

    def test_nouveautes(self):
        a = {"total": 45, ap.LUMIERE: 24, ap.PRISE: 6}
        self.assertEqual(ap.nouveautes(a, a), "")
        self.assertEqual(ap.nouveautes(a, {**a, "total": 46, ap.LUMIERE: 25}), "1 nouvel appareil détecté (1 lampe).")
        self.assertEqual(ap.nouveautes(a, {"total": 48, ap.LUMIERE: 26}), "3 nouveaux appareils détectés (2 lampes).")

    def test_etats(self):
        """Réponses réelles de Google, noms changés."""
        e = ap.lire_etat("Le chauffage est réglé sur 22,5 degrés, avec une température actuelle de 25 degrés.")
        self.assertEqual((e["allume"], e["consigne"], e["mesure"]), (True, 22.5, 25.0))
        e = ap.lire_etat("Clim est éteint et la température est actuellement de 24 degrés.")
        self.assertEqual((e["allume"], e["consigne"], e["mesure"]), (False, None, 24.0))
        self.assertTrue(ap.lire_etat("Sapin est allumé.")["allume"])
        self.assertFalse(ap.lire_etat("Excusez-moi, je ne trouve pas Télé pour l'instant.")["joignable"])
        noms = ["Lit", "Lit bas", "Divan"]
        self.assertEqual(ap.lire_lumieres("24 lumières sont éteintes", noms), dict.fromkeys(noms, False))
        self.assertEqual(ap.lire_lumieres("Lit bas et Divan sont allumés. Et 22 lumières sont éteintes", noms),
                         {"Lit": False, "Lit bas": True, "Divan": True})
        self.assertEqual(ap.lire_lumieres("7 lumières sont allumées. Et 2 lumières sont éteintes", noms), {})
        self.assertEqual(ap.lire_lumieres("", noms), {})


class TestEnceintes(unittest.TestCase):
    def setUp(self):
        self.cast = MagicMock(uuid="u1", model_name="Nest")
        self.cast.name = "Salon"
        self.cast.status = NS(volume_level=0.42, volume_muted=False)
        self.cast.media_controller.status = NS(player_state="IDLE", title=None, artist=None, media_session_id=None, supports_queue_next=False,
            supports_queue_prev=False, supports_seek=False, duration=None, adjusted_current_time=None)
        self.e = Enceintes()
        self.e._trouvee(self.cast)

    def test_liste_et_volume(self):
        self.assertEqual(self.e.lister()[0]["volume"], 42)
        self.e.commander("u1", "volume", 30)
        self.cast.set_volume.assert_called_with(0.3)

    def test_piste_et_position(self):
        self.cast.media_controller.status.media_session_id = 1
        self.e.commander("u1", "suivant")
        self.cast.media_controller.queue_next.assert_called_once()
        self.e.commander("u1", "position", -5)
        self.cast.media_controller.seek.assert_called_with(0.0)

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


def flux(*items):
    corps = "".join(f"<item><title>{t}</title><pubDate>Sat, 26 Dec 2026 07:00:00 +0100</pubDate>"
                    f"<enclosure url='{u}' type='{g}'/></item>" for t, u, g in items)
    return f"<rss><channel><title>Émission</title>{corps}</channel></rss>".encode()


class TestPodcasts(unittest.TestCase):
    def lire(self, contenu):
        with patch("overdomo.ecoute.requests.get") as get:
            get.return_value.__enter__.return_value.iter_content.return_value = [contenu[i:i + 50] for i in range(0, len(contenu), 50)]
            return ecoute.episodes("https://exemple.test/flux")

    def test_episodes(self):
        l = self.lire(flux(("A &amp; B", "https://x.test/a.mp3?p=1&amp;q=2", "audio/mpeg"), ("Vidéo", "https://x.test/v.mp4", "video/mp4"),
                           ("Local", "file:///c:/x.mp3", "audio/mpeg"), ("C", "https://x.test/c.m4a", "audio/x-m4a")))
        self.assertEqual(l, [
            {"nom": "A & B", "jour": "26/12", "url": "https://x.test/a.mp3?p=1&q=2", "type": "audio/mpeg"},
            {"nom": "C", "jour": "26/12", "url": "https://x.test/c.m4a", "type": "audio/mp4"}])
        self.assertEqual(len(self.lire(flux(*[(str(i), "https://x.test/a.mp3", "audio/mpeg") for i in range(60)]))), ecoute.EPISODES)

    def test_annuaire(self):
        with patch("overdomo.ecoute.requests.get") as get:
            get.return_value.json.return_value = {"results": [{"collectionName": "Sans flux"}, {"collectionName": "B", "feedUrl": "https://x.test/b"}]}
            self.assertEqual(ecoute.chercher_podcast("b"), ("B", "https://x.test/b"))
            get.return_value.json.return_value = {"results": []}
            with self.assertRaisesRegex(OverDomoError, "Aucun podcast"):
                ecoute.chercher_podcast("zzz")

    def test_flux_casse(self):
        with self.assertRaisesRegex(OverDomoError, "répond pas"):
            self.lire(b"<html><p>panne</html>")
        with self.assertRaisesRegex(OverDomoError, "Aucun"):
            self.lire(flux())


class TestFenetre(unittest.TestCase):
    def setUp(self):
        self.assistant, self.enceintes, self.maj = MagicMock(), MagicMock(), MagicMock(disponible=None)
        self.assistant.connecte.return_value, self.assistant.expire = True, False
        self.enceintes.lister.return_value = [{
            "id": "u1", "nom": "Salon", "modele": "Nest", "pret": True, "volume": 42, "muet": True,
            "etat": "PAUSED", "titre": "Morceau", "suivant": True, "precedent": False, "deplacable": True,
            "position": 60.0, "duree": 240.0}]
        config.enregistrer({**config.DEFAUT, "appareils": ap.lire_page(PAGE)})
        self.reponses = {"est-ce que la lumière est allumée ?": "Divan est allumé. Et 2 lumières sont éteintes"}
        self.assistant.dire.side_effect = lambda q, langue=None: self.reponses.get(q, "D'accord")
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
            if isinstance(e, (ctk.CTkButton, Bouton)):
                yield e.cget("text"), e
            yield from self.boutons(e)

    def etat(self, piece, nom):
        return {True: "Allumé", False: "Éteint", None: ""}[self.f._objets[piece, nom].allume]

    def appareil(self, nom):
        return next(a for a in self.f._appareils if a["nom"] == nom)

    def test_lumieres(self):
        self.attendre(lambda: self.etat("Salon", "Divan") == "Allumé")
        self.assertEqual(self.etat("Bureau", "Bureau"), "Éteint")
        self.assertEqual(self.assistant.dire.call_count, 1)
        self.f._objets["Bureau", "Bureau"].invoke()
        self.attendre(lambda: self.etat("Bureau", "Bureau") == "Allumé")
        self.assistant.dire.assert_called_with("allume la lumière Bureau")
        self.reponses["éteins Divan"] = "Désolé, Divan est indisponible."
        self.f._objets["Salon", "Divan"].invoke()
        self.attendre(lambda: "indisponible" in self.f.message.cget("text"))
        self.assertEqual(self.etat("Salon", "Divan"), "Allumé")

    def test_piece(self):
        """Trop de lampes pour la fenêtre : une tuile par pièce, et un clic ouvre la pièce."""
        self.attendre(lambda: self.etat("Salon", "Divan") == "Allumé")
        self.f._place = 1, 2
        self.f._ouvrir(None)
        tuile, lampes = self.f._tuiles_pieces["Salon"]
        self.assertTrue(tuile.allume)
        tuile.invoke()
        self.attendre(lambda: self.f.message.cget("text") == "C'est fait.")
        dits = [c.args[0] for c in self.assistant.dire.call_args_list]
        self.assertEqual(sorted(d for d in dits if d.startswith("éteins")), ["éteins Divan", "éteins lit"])
        self.assertFalse(tuile.allume)
        tuile.ouvrir()
        self.assertEqual(set(self.f._objets), {("Salon", a["nom"]) for a in lampes})

    def test_autres(self):
        self.reponses["quelle est la température de Clim ?"] = "Le chauffage est réglé sur 22,5 degrés, avec une température actuelle de 25 degrés."
        self.f._aller("Autres")
        self.attendre(lambda: "25" in self.f._objets["Salon", "Clim"].detail)
        self.assertIsNone(self.f._objets["Salon", "Sapin"].ouvrir)
        self.f._objets["Salon", "Clim"].ouvrir()
        plus = dict(self.boutons(self.f.page))["+"]
        plus.invoke()
        plus.invoke()
        dict(self.boutons(self.f.page))["‹  Retour"].invoke()  # quitter la page n'annule pas la demande
        self.attendre(lambda: any(c.args[0] == "règle Clim sur 23,5 degrés" for c in self.assistant.dire.call_args_list))
        self.assertFalse(any("sur 23 " in c.args[0] for c in self.assistant.dire.call_args_list))

    def dits(self):
        return [c.args for c in self.assistant.dire.call_args_list]

    def test_teintes(self):
        """Chaque teinte se retrouve elle-même, et les pures donnent le bon nom."""
        for nom, (_, code) in ap.TEINTES.items():
            h, s, _ = colorsys.rgb_to_hsv(*(int(code[i:i + 2], 16) / 255 for i in (1, 3, 5)))
            self.assertEqual(ap.teinte_anglaise(h, s), nom)
        self.assertEqual(ap.plus_proche(0.99, 1, ap.TEINTES_FR), "rouge")
        self.assertEqual(ap.phrase_anglaise({"nom": "Salon", "type": ap.LUMIERE}, {"Salon"}, "red"), "set the Salon light to red")

    def test_couleur(self):
        self.f._ouvrir(self.appareil("Divan"))
        self.f.update()
        r = self.f.roue._cote / 2
        self.reponses["set Divan to blue"] = "Got it, changing Divan to blue."
        a = math.radians(240)
        self.f.roue._appui(MagicMock(x=r + 0.9 * r * math.cos(a), y=r - 0.9 * r * math.sin(a)))
        self.assertEqual((self.f.l_couleur.cget("text"), self.f.c_force.get()), ("Bleu", 100))
        self.f.roue._choisir()
        self.attendre(lambda: self.f.message.cget("text") == "C'est fait.")
        self.assertIn(("set Divan to blue", "en-US"), self.dits())
        self.assertNotIn(("change la couleur de Divan en bleu",), self.dits())
        self.f.c_blanc.set(0)
        self.f.c_blanc._bouge(0)
        self.f._ouvrir(None)  # quitter la page n'annule pas le réglage
        self.reponses["mets Divan à 2000 kelvins"] = "OK, je change la couleur"
        self.attendre(lambda: ("mets Divan à 2000 kelvins",) in self.dits())

    def test_couleur_en_francais_si_nom_incompris(self):
        self.reponses.update({"set Divan to red": "", "change la couleur de Divan en rouge": "Je change en rouge."})
        divan = self.appareil("Divan")
        for _ in range(2):
            self.f._regler_lampes("x", [divan], "couleur", (0, 1))
            self.attendre(lambda: self.f.message.cget("text") == "C'est fait.")
        self.assertEqual(self.dits().count(("set Divan to red", "en-US")), 1)  # retenu : pas de second essai
        self.reponses["change la couleur de Divan en rouge"] = ""
        self.f._regler_lampes("x", [divan], "couleur", (0, 1))
        self.attendre(lambda: "n'a pas pu régler : Divan" in self.f.message.cget("text"))

    def test_couleur_de_la_piece(self):
        lampes = [a for a in self.f._appareils if a["type"] == ap.LUMIERE and a["piece"] == "Salon"]
        self.attendre(lambda: self.etat("Salon", "Divan") == "Allumé")
        self.f._ouvrir("Salon")
        dict(self.boutons(self.f.page))["Couleurs de la pièce"].invoke()
        self.assistant.dire.reset_mock()
        self.f.c_luminosite.set(30)
        self.f.c_luminosite._bouge(30)
        self.attendre(lambda: self.f.message.cget("text") == "C'est fait.")
        self.assertEqual(self.dits(), [(ap.phrase("Divan", "luminosite", 30),)])  # la seule allumée
        self.f._recevoir_etats({self.f._cle(a): {"allume": False} for a in lampes})
        self.assistant.dire.reset_mock()
        self.f._regler_lampes("s", lampes, "blanc", 3000)
        self.attendre(lambda: len(self.dits()) == len(lampes))

    def test_dernier_choix_seulement(self):
        """Pendant un réglage de pièce, un nouveau choix remplace le précédent."""
        lampes = [{"nom": f"L{i}", "piece": "Z", "type": ap.LUMIERE, "hors_ligne": False} for i in range(5)]
        self.attendre(lambda: self.assistant.dire.called)
        self.assistant.dire.reset_mock()
        self.assistant.dire.side_effect = lambda q, langue=None: time.sleep(0.05) or "OK"
        self.f._regler_lampes("z", lampes, "blanc", 2000)
        self.f._regler_lampes("z", lampes, "blanc", 5000)
        self.attendre(lambda: self.f.message.cget("text") == "C'est fait.")
        self.assertLessEqual(sum("2000" in d[0] for d in self.dits()), 1)
        self.assertEqual(sum("5000" in d[0] for d in self.dits()), 5)

    def test_feuillets(self):
        self.f._place = 1, 1
        self.f._ouvrir(None)
        vus = set(self.f._tuiles_pieces) | {p for p, _ in self.f._objets}
        while dict(self.boutons(self.f.page))["Suivant  ›"].cget("state") == "normal":
            dict(self.boutons(self.f.page))["Suivant  ›"].invoke()
            vus |= set(self.f._tuiles_pieces) | {p for p, _ in self.f._objets}
        self.assertEqual(vus, {a["piece"] for a in self.f._appareils if a["type"] == ap.LUMIERE})

    def test_reglages_du_programme(self):
        self.f._aller("Réglages")
        self.maj.verifier.return_value = None
        self.f.b_verifier.invoke()
        self.attendre(lambda: "à jour" in self.f.message.cget("text"))
        source = Path(config.DOSSIER, "photo.jpg")
        Image.new("RGB", (900, 1500), "red").save(source)
        with patch("overdomo.fenetre.filedialog.askopenfilename", return_value=str(source)):
            self.f._choisir_decor()
        self.assertTrue(Path(config.DOSSIER, "decor.png").exists())
        dict(self.boutons(self.f.page))["Retirer"].invoke()
        self.f.update()
        self.assertFalse(Path(config.DOSSIER, "decor.png").exists())
        self.assertTrue(source.exists())
        source.unlink()

    def test_bouton_reapparait_a_l_expiration(self):
        self.assertFalse(self.f.c_google.winfo_manager())
        self.assistant.connecte.return_value, self.assistant.expire = False, True
        self.attendre(lambda: self.f.c_google.winfo_manager())
        self.assertIn("expiré", self.f.l_google.cget("text"))

        def connecter():
            self.assistant.connecte.return_value, self.assistant.expire = True, False

        self.assistant.connecter.side_effect = connecter
        self.assistant.dire.reset_mock()
        self.f.b_google.invoke()
        self.attendre(lambda: not self.f.c_google.winfo_manager() and self.assistant.dire.called)

    def test_nouvel_appareil(self):
        self.reponses.update({ap.COMPTAGES["total"]: "5 appareils sont éteints", ap.COMPTAGES[ap.PRISE]: "1 prise est allumée"})
        self.f._verifier_appareils()
        self.attendre(lambda: config.charger()["comptes"].get("total") == 5)  # premier comptage : rien à signaler
        self.assertIsNone(self.f._nouveaux)
        self.reponses.update({ap.COMPTAGES["total"]: "6 appareils sont éteints", ap.COMPTAGES[ap.PRISE]: "2 prises sont allumées"})
        self.f._verifier_appareils()
        self.attendre(lambda: self.f.c_nouveaux.winfo_manager())
        self.assertEqual(self.f.l_nouveaux.cget("text"), "1 nouvel appareil détecté (1 prise).")
        dict(self.boutons(self.f.c_nouveaux))["Ignorer"].invoke()
        self.attendre(lambda: not self.f.c_nouveaux.winfo_manager())
        self.assertEqual(config.charger()["comptes"]["total"], 6)
        self.reponses[ap.COMPTAGES["total"]] = "4 appareils sont éteints"
        self.assistant.dire.reset_mock()
        self.f._verifier_appareils()
        self.attendre(lambda: self.assistant.dire.called)
        self.assertEqual(config.charger()["comptes"]["total"], 6)

    def test_sans_appareil(self):
        config.enregistrer(config.DEFAUT)
        self.f._construire()
        self.assertIn("Récupérer mes appareils", dict(self.boutons(self.f.page)))

    def test_enceinte(self):
        self.f._aller("Son")
        self.f._actualiser()
        self.assertIn("Enceinte bureau", self.f.l_absentes.cget("text"))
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

    def deux_enceintes(self):
        salon = self.enceintes.lister.return_value[0]
        self.enceintes.lister.return_value = [salon, {**salon, "id": "u2", "nom": "Cuisine"}]
        self.f._aller("Son")
        self.f._actualiser()
        return self.f._lignes["u1"], self.f._lignes["u2"]

    def test_musique_sur_l_enceinte(self):
        _, cuisine = self.deux_enceintes()
        self.attendre(lambda: self.assistant.dire.called)  # lecture des états à l'ouverture
        self.assistant.dire.reset_mock()
        cuisine["Spotify"].invoke()
        self.assistant.dire.assert_not_called()
        cuisine["musique"].insert(0, " Rick  Astley ")
        demande = "joue Rick Astley sur YouTube Music sur Cuisine"
        for reponse, attendu in (("Je la lance sur Cuisine…", "Je la lance"), ("", "pas répondu")):
            self.reponses[demande] = reponse
            cuisine["YouTube Music"].invoke()
            self.attendre(lambda: attendu in self.f.message.cget("text"))
            self.assistant.dire.assert_called_with(demande)
            self.attendre(lambda: cuisine["YouTube Music"].cget("state") == "normal")

    def test_podcast_par_enceinte(self):
        salon, cuisine = self.deux_enceintes()
        double = [{"nom": "Titre", "jour": "26/12", "url": f"https://x.test/{i}.mp3", "type": "audio/mpeg"} for i in (1, 2)]
        cuisine["podcast"].set("LEGEND")
        with patch("overdomo.ecoute.episodes", return_value=double):
            self.f._choisir_podcast(cuisine, "LEGEND")
            self.attendre(lambda: cuisine["ecouter"].cget("text") == "Lancer")
        self.assertEqual((len(cuisine["episodes"]), salon["episodes"], salon["ecouter"].cget("text")), (2, {}, "Chercher"))
        cuisine["episode"].set(list(cuisine["episodes"])[1])
        cuisine["ecouter"].invoke()
        self.attendre(lambda: self.enceintes.commander.called)
        self.enceintes.commander.assert_called_with("u2", "ecouter", double[1])
        with patch("overdomo.ecoute.episodes", side_effect=OverDomoError("Ce podcast ne répond pas")):
            self.f._choisir_podcast(cuisine, "LEGEND")
            self.attendre(lambda: cuisine["episode"].get() == "Indisponible")
        self.assertEqual((cuisine["ecouter"].cget("text"), cuisine["ecouter"].cget("state")), ("Chercher", "normal"))

    def test_podcast_ecrit(self):
        l, _ = self.deux_enceintes()
        episode = {"nom": "T", "jour": "", "url": "https://x.test/1.mp3", "type": "audio/mpeg"}
        l["podcast"].set("mon emission")
        with patch("overdomo.ecoute.chercher_podcast", return_value=("Mon Émission", "https://x.test/flux")) as chercher, \
                patch("overdomo.ecoute.episodes", return_value=[episode]) as lire:
            l["ecouter"].invoke()
            self.attendre(lambda: l["ecouter"].cget("text") == "Lancer")
        chercher.assert_called_once_with("mon emission")
        lire.assert_called_once_with("https://x.test/flux")
        self.assertEqual(l["podcast"].get(), "Mon Émission")
        self.enceintes.commander.assert_not_called()
        l["ecouter"].invoke()
        self.attendre(lambda: self.enceintes.commander.called)
        self.enceintes.commander.assert_called_with("u1", "ecouter", episode)

    def test_radio_ecrite(self):
        _, cuisine = self.deux_enceintes()
        self.attendre(lambda: self.assistant.dire.called)
        for ecrit, dit in (("  Sud  Radio ", "joue la radio Sud Radio sur Cuisine"), ("Radio Contact", "joue la Radio Contact sur Cuisine")):
            self.reponses[dit] = f"Je lance {ecrit}"
            cuisine["radio"].set(ecrit)
            self.attendre(lambda: cuisine["lancer"].cget("state") == "normal")
            cuisine["lancer"].invoke()
            self.attendre(lambda: ecrit in self.f.message.cget("text"))
            self.assistant.dire.assert_called_with(dit)
        self.enceintes.commander.assert_not_called()

    def test_theme_change_pendant_le_chargement(self):
        _, cuisine = self.deux_enceintes()
        cuisine["podcast"].set("LEGEND")
        with patch("overdomo.ecoute.episodes", side_effect=lambda _: time.sleep(0.3) or [{"nom": "T", "jour": "", "url": "https://x.test/1.mp3", "type": "audio/mpeg"}]):
            self.f._choisir_podcast(cuisine, "LEGEND")
            self.f._construire()
            fin = time.time() + 1
            while time.time() < fin:
                self.f.update()
                time.sleep(0.01)
        self.assertEqual(cuisine["episodes"], {})

    def test_long_titre_entier(self):
        titre = "Un artiste au nom interminable · Un titre vraiment très long qui dépasse largement la ligne " * 2
        self.enceintes.lister.return_value[0]["titre"] = titre
        self.f._aller("Son")
        self.f._actualiser()
        self.assertIn(titre, self.f._lignes["u1"]["infos"].cget("text"))

    def test_reglages_enceinte(self):
        self.f._aller("Son")
        self.f._actualiser()
        l = self.f._lignes["u1"]
        self.assertEqual((l["temps"].cget("text"), l["barre"].get()), ("1:00 / 4:00", 25))
        self.assertEqual((bool(l["suivant"].winfo_manager()), bool(l["precedent"].winfo_manager())), (True, False))
        l["avancer"].invoke()
        self.attendre(lambda: self.enceintes.commander.called)
        self.enceintes.commander.assert_called_with("u1", "position", 90.0)
        self.f._programmer("u1", 15)
        self.f._actualiser()
        self.assertEqual(l["reste"].cget("text"), "Arrêt dans 15 min")
        self.f._minuteurs["u1"] = 0
        self.attendre(lambda: self.enceintes.commander.call_args.args[1] == "stop")
        self.assertEqual(self.f._minuteurs, {})

    def test_volume_envoye_une_fois(self):
        self.f._aller("Son")
        self.f._actualiser()
        curseur = self.f._lignes["u1"]["volume"]
        for v in (50, 60, 70):
            curseur.set(v)
            curseur._bouge(v)
        self.attendre(lambda: self.enceintes.commander.called)
        self.enceintes.commander.assert_called_once_with("u1", "volume", 70)
        self.assertEqual(curseur.get(), 70)

    def test_erreur_affichee(self):
        self.assistant.dire.side_effect = OverDomoError("panne")
        bouton = self.f._objets["Salon", "Divan"]
        bouton.invoke()
        self.attendre(lambda: self.f.message.cget("text") == "panne" and bouton.cget("state") == "normal")

    def test_tous_les_themes(self):
        self.assertEqual(len(THEMES), 12)
        for nom, theme in THEMES.items():
            self.f._changer_theme(nom)
            self.attendre(lambda: self.f.cget("fg_color") == theme.fond)
            self.assertIn(("Salon", "Divan"), self.f._objets)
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
