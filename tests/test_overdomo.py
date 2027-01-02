import base64
import gc
import hashlib
import io
import itertools
import json
import os
import tempfile
import math
import colorsys
import threading
import time
import traceback
import unittest
import wave
import winreg
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import MagicMock, call, patch

os.environ["OVERDOMO_HOME"] = tempfile.mkdtemp()

import customtkinter as ctk
import grpc
import requests
from PIL import Image
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from google.auth.exceptions import RefreshError
from google.oauth2.credentials import Credentials

from overdomo import OverDomoError, __main__, config, misesajour, systeme
from overdomo import appareils as ap
from overdomo import annuaires, dessin, ecoute, ordinateur, youtube
from overdomo.dessin import Bouton, Choix, Tuile
from overdomo.assistant import SCOPES, Assistant, html_en_texte
from overdomo.collection import DROITS, Collection, Refus
from overdomo.compte import IDENTITE
from overdomo.enceintes import Enceintes
from overdomo.fenetre import Fenetre
from overdomo.page_playlist import CHANTEURS, OPTIONS, TITRES, PageListes, PagePlaylist
from overdomo.ordinateur import Ordinateur
from overdomo.playlist import ECHEC, INTERROMPUE, SUIVANT, Playlist
from overdomo.themes import THEMES


def connu(nom):
    return next(c for liste in annuaires.CATALOGUE.values() for c in liste if c["nom"] == nom)


def vider_annuaires():
    for cache in (annuaires.chercher_annuaire, annuaires._radios_du_style, annuaires._podcasts_du_style, annuaires._artistes_proches,
                  annuaires._titres_de, annuaires._identifiant):
        cache.cache_clear()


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
        cible = "google.oauth2.credentials.Credentials.refresh"
        with patch(cible, side_effect=RefreshError("panne", retryable=True)), self.assertRaisesRegex(OverDomoError, "Réessaie"):
            a.dire("allume")
        self.assertTrue(a.connecte())
        with patch(cible, side_effect=RefreshError("invalid_grant")), self.assertRaisesRegex(OverDomoError, "expiré"):
            a.dire("allume")
        self.assertFalse(a.connecte())
        with patch.object(config, "secret_client"), patch("google_auth_oauthlib.flow.InstalledAppFlow") as flux:
            lancer = flux.from_client_secrets_file.return_value.run_local_server
            identite = base64.urlsafe_b64encode(json.dumps({"email": "autre@exemple.test"}).encode()).decode().rstrip("=")
            for jeton, adresse in ((f"x.{identite}.x", "autre@exemple.test"), (None, ""), ("illisible", "")):
                lancer.return_value = Credentials("t", "r", id_token=jeton)
                a.connecter()
                self.assertEqual((a.connecte(), a.compte()), (True, adresse))
            self.assertNotIn("login_hint", lancer.call_args.kwargs)
            self.assertIn("select_account", lancer.call_args.kwargs["prompt"])
            lancer.side_effect = Warning("Scope has changed")  # une case décochée chez Google
            with self.assertRaisesRegex(OverDomoError, "coche"):
                a.connecter()
        self.assertTrue(a.connecte())

    def test_compte_garde_apres_renouvellement(self):
        """Un jeton d'une ancienne version, sans adresse, sert encore ; l'adresse survit au renouvellement."""
        a = Assistant("fr-FR")
        self.addCleanup(a._jeton.unlink, missing_ok=True)
        base = {"client_id": "x", "client_secret": "x", "refresh_token": "x"}
        for compte in ("", "moi@exemple.test"):
            config.ecrire(a._jeton, json.dumps({**base, "scopes": [*IDENTITE, *SCOPES], **({"account": compte} if compte else {})}))
            a._oublier()
            with patch("google.oauth2.credentials.Credentials.refresh") as renouveler:
                self.assertEqual(a._identifiants().scopes, SCOPES)  # rien de plus que ce qu'un ancien jeton permet
                renouveler.assert_called_once()
            self.assertEqual(a.compte(), compte)

    def test_deux_comptes(self):
        maison, son = Assistant("fr-FR"), Assistant("fr-FR", "token_youtube.json", [*SCOPES, *DROITS])
        self.addCleanup(maison._jeton.unlink, missing_ok=True)
        for a, compte in ((maison, "maison@exemple.test"), (son, "son@exemple.test")):
            self.assertFalse(a.enregistre())
            config.ecrire(a._jeton, json.dumps({"account": compte}))
        self.assertEqual((maison.compte(), son.compte()), ("maison@exemple.test", "son@exemple.test"))
        son.expire = True
        self.assertEqual((son.connecte(), son.enregistre()), (False, True))
        son.retirer()
        self.assertEqual((son.enregistre(), son.expire, maison.compte()), (False, False, "maison@exemple.test"))

    def test_un_seul_compte_pour_la_musique(self):
        """Le jeton d'avant sert dans la limite de ses droits, sans en demander d'autres à Google."""
        jeton, ancien = config.DOSSIER / "token_youtube.json", config.DOSSIER / "token_enceintes.json"
        base = {"client_id": "x", "client_secret": "x", "refresh_token": "x"}
        for fichier in (jeton, ancien):
            self.addCleanup(fichier.unlink, missing_ok=True)
        self.assertEqual((__main__.compte_musique("fr-FR").enregistre(), __main__.compte_musique("fr-FR").permet()), (False, False))
        config.ecrire(jeton, json.dumps({**base, "account": "playlists@exemple.test", "scopes": DROITS}))
        config.ecrire(ancien, json.dumps({**base, "account": "enceintes@exemple.test", "scopes": SCOPES}))
        for adresse, accordes, manquants in (("playlists@exemple.test", DROITS, SCOPES), ("enceintes@exemple.test", SCOPES, DROITS)):
            son = __main__.compte_musique("fr-FR")
            self.assertEqual((son.compte(), son.permet(accordes), son.permet(manquants), son.permet(), ancien.exists()),
                             (adresse, True, False, False, False))
            with patch("google.oauth2.credentials.Credentials.refresh"):
                self.assertEqual(son._identifiants().scopes, accordes)
            son._oublier()
            self.assertFalse(son.permet())  # les droits survivent au renouvellement
            jeton.unlink()
            config.ecrire(ancien, json.dumps({**base, "account": "enceintes@exemple.test", "scopes": SCOPES}))
        son = __main__.compte_musique("fr-FR")
        self.assertFalse(son.permet())
        with patch.object(config, "secret_client"), patch("google_auth_oauthlib.flow.InstalledAppFlow") as flux:
            flux.from_client_secrets_file.return_value.run_local_server.return_value = Credentials("t", "r", scopes=[*IDENTITE, *SCOPES, *DROITS])
            son.connecter("premium@exemple.test")
            self.assertEqual(flux.from_client_secrets_file.call_args.args[1], [*IDENTITE, *SCOPES, *DROITS])
        self.assertTrue(son.permet())

    def test_connexion_annulee(self):
        """Le vrai serveur local attend la réponse de Google ; Annuler le libère et garde le compte actuel."""
        a = Assistant("fr-FR")
        a.annuler()  # rien en cours : sans effet
        self.addCleanup(a._jeton.unlink, missing_ok=True)
        config.ecrire(a._jeton, json.dumps({"account": "moi@exemple.test"}))
        secret = config.DOSSIER / "client_secret_test.json"
        self.addCleanup(secret.unlink, missing_ok=True)
        config.ecrire(secret, json.dumps({"installed": {"client_id": "c", "client_secret": "s", "token_uri": "https://x.test/t",
                                                        "auth_uri": "https://x.test/a", "redirect_uris": ["http://localhost"]}}))
        with patch.object(config, "secret_client", return_value=secret), patch("webbrowser.get") as navigateur:
            navigateur.return_value.open.side_effect = lambda *_, **__: threading.Timer(0.2, a.annuler).start()
            with self.assertRaisesRegex(OverDomoError, "annulée"):
                a.connecter("autre@exemple.test")
        adresse = navigateur.return_value.open.call_args.args[0]
        self.assertIn("login_hint=autre%40exemple.test", adresse)
        self.assertNotIn("select_account", adresse)
        self.assertEqual(a.compte(), "moi@exemple.test")
        self.assertTrue(a._connexion.acquire(blocking=False))  # on peut recommencer

    def test_envoi_et_repli_html(self):
        with patch.object(Assistant, "_identifiants"), patch("gassist_text.TextAssistant") as T:
            T.return_value.assist.return_value = ("", b"<p>Fait</p> <p>Essayer de dire</p> <p>Autre</p>", b"")
            a = Assistant("fr-FR")
            self.assertEqual([a.dire(" allume "), a.dire("allume")], ["Fait", "Fait"])
            self.assertEqual(T.call_count, 1)  # la connexion resert
            self.assertEqual(T.call_args.kwargs["language_code"], "fr-FR")
            a.dire("x", "en-US")
            self.assertEqual(T.call_args.kwargs["language_code"], "en-US")
            a.fermer()
            self.assertEqual(T.return_value.close.call_count, 2)

    def test_connexion_trop_vieille(self):
        with patch.object(Assistant, "_identifiants"), patch("gassist_text.TextAssistant") as T:
            T.return_value.assist.return_value = ("ok", None, b"")
            a = Assistant("fr-FR")
            a.dire("a")
            with patch("overdomo.assistant.time.time", return_value=time.time() + 600):
                a.dire("b")
            self.assertEqual(T.call_count, 2)

    def test_connexion_perdue_pendant_une_veille(self):
        class Coupure(grpc.RpcError):
            def code(self):
                return grpc.StatusCode.UNAVAILABLE

            def details(self):
                return "coupée"

        with patch.object(Assistant, "_identifiants"), patch("gassist_text.TextAssistant") as T:
            a = Assistant("fr-FR")
            T.return_value.assist.side_effect = [("ok", None, b""), Coupure(), ("ok", None, b""), Coupure(), Coupure()]
            self.assertEqual([a.dire("a"), a.dire("b")], ["ok", "ok"])
            with self.assertRaisesRegex(OverDomoError, "coupée"):  # une connexion neuve échoue aussi : on le dit
                a.dire("c")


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

    def test_changements_a_reporter(self):
        l = ap.lire_page(PAGE)
        bureau, divan, lit = l[1], l[2], l[3]
        ap.changer(divan, "nom", "Canapé")
        for a in l:
            if a["piece"] == "Bureau":
                ap.changer(a, "piece", "Atelier")
        ap.changer(lit, "piece", "Chambre")
        self.assertEqual(ap.ecarts(l), [("Pièce", "Bureau", "Atelier"), ("Nom", "Divan", "Canapé"),
                                        ("Pièce de lit", "Salon", "Chambre")])
        # Google reçoit toujours les noms qu'il connaît.
        self.assertEqual((ap.nom_parle(divan, {"Bureau", "Salon"}), ap.nom_parle(bureau, {"Bureau"})), ("Divan", "la lumière Bureau"))
        # Nouvel import, avant puis après avoir changé le nom chez Google.
        l = ap.ranger(l, l[::-1])
        frais = ap.reprendre(l, ap.lire_page(PAGE))
        self.assertEqual([(a["piece"], a["nom"]) for a in frais], [(a["piece"], a["nom"]) for a in l])
        self.assertEqual(ap.ecarts(frais)[0], ("Pièce", "Bureau", "Atelier"))
        apres = ap.reprendre(l, ap.lire_page(PAGE.replace("Divan", "Canapé") + tuile("lightbulb", "Neuve")))
        self.assertEqual([e[0] for e in ap.ecarts(apres)], ["Pièce", "Pièce de lit"])
        self.assertEqual(apres[-1]["nom"], "Neuve")
        ap.changer(lit, "piece", "Salon")  # retour en arrière : plus rien à reporter
        self.assertNotIn("piece_google", lit)

    def test_ranger(self):
        l = [{"n": c} for c in "aBcDe"]
        self.assertEqual("".join(x["n"] for x in ap.ranger(l, [l[4], l[0], l[2]])), "eBaDc")

    def test_reconnu(self):
        a = {"nom": "Divan"}
        for reponse, attendu in (("Divan est éteint", "ok"), ("Excusez-moi, Divan n'est pas disponible actuellement.", "hors"),
                                 ("", "inconnu"), ("Malheureusement, cet appareil n'a pas encore été configuré.", "inconnu"),
                                 ("Lit et Bureau sont éteints", "inconnu")):
            self.assertEqual(ap.reconnu(a, reponse), attendu)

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
        self.assertEqual(ap.lire_resume("24 lumières sont éteintes", noms), dict.fromkeys(noms, False))
        self.assertEqual(ap.lire_resume("Lit bas et Divan sont allumés. Et 22 lumières sont éteintes", noms),
                         {"Lit": False, "Lit bas": True, "Divan": True})
        self.assertEqual(ap.lire_resume("7 lumières sont allumées. Et 2 lumières sont éteintes", noms), {})
        self.assertEqual(ap.lire_resume("", noms), {})
        prises = ["Sapin", "Four"]
        self.assertEqual(ap.lire_resume("2 prises connectées sont allumées.", prises), dict.fromkeys(prises, True))
        self.assertEqual(ap.lire_resume("1 prise connectée est allumée.", prises), {})  # laquelle ?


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
        m = self.preparer("9999.101.0")
        self.assertEqual(m.verifier(), "9999.1.1.0")
        self.assertEqual(m.telecharger().read_bytes(), b"setup")

    def test_deja_a_jour(self):
        self.assertIsNone(self.preparer("0.1.0").verifier())
        with patch.object(misesajour, "VERSION", "2026.12.28.905"):
            self.assertIsNone(self.preparer("2026.1228.905").verifier())
            self.assertIsNone(self.preparer("2026.1227.2359").verifier())

    def test_version_par_date(self):
        """Publiée en trois nombres, pour les OverDomo d'avant ; montrée en quatre."""
        self.assertEqual(misesajour.publiee("2026.12.28.905"), "2026.1228.905")
        self.assertEqual(misesajour.publiee("2027.1.5.7"), "2027.105.7")
        with patch.object(misesajour, "VERSION", "2026.12.28.905"):
            m = self.preparer("2027.105.7")
            self.assertEqual(m.verifier(), "2027.1.5.7")
            self.assertEqual(m.telecharger().read_bytes(), b"setup")

    def test_notes(self):
        self.assertEqual(misesajour.notes("Du neuf\n\n**Full Changelog**: https://x.test/compare"), "Du neuf")
        self.assertEqual(misesajour.notes(None), "")

    def test_essais_au_demarrage(self):
        """GitHub injoignable : nouvel essai après 1 min puis 5 min ; une version trouvée est à proposer."""
        m, attentes = self.preparer("9999.101.0"), []
        ouvrir, pannes = misesajour._ouvrir, [OSError("hors ligne"), OSError("hors ligne")]
        with patch.object(misesajour, "_ouvrir", lambda u: (_ for _ in ()).throw(pannes.pop()) if pannes else ouvrir(u)), \
                patch.object(m._arret, "wait", lambda s: attentes.append(s) or s == misesajour.INTERVALLE):
            m._surveiller()
        self.assertEqual(attentes, [0, 60, 300, misesajour.INTERVALLE])
        self.assertTrue(m.disponible["proposer"])

    def test_fichier_modifie_ou_ancien_renomme(self):
        for options in ({"recu": b"pirate"}, {"signee": "1.0.0"}):
            m = self.preparer("9999.101.1", **options)
            m.verifier()
            with self.assertRaisesRegex(OverDomoError, "signature"):
                m.telecharger()
            self.assertFalse((config.DOSSIER / "maj" / "OverDomo-Setup-9999.101.1.exe").exists())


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

    def test_flux_casse(self):
        with self.assertRaisesRegex(OverDomoError, "répond pas"):
            self.lire(b"<html><p>panne</html>")
        with self.assertRaisesRegex(OverDomoError, "Aucun"):
            self.lire(flux())


class TestAnnuaires(unittest.TestCase):
    def setUp(self):
        vider_annuaires()
        self.lire = patch("overdomo.annuaires.requests.get", side_effect=self.repondre).start()
        self.addCleanup(patch.stopall)
        self.reponses = {}

    def repondre(self, adresse, params, timeout):
        """La réponse prévue pour la première adresse qui convient ; une fonction reçoit les paramètres."""
        contenu = next(r for morceau, r in self.reponses.items() if morceau in adresse)
        if isinstance(contenu, Exception):
            raise contenu
        return MagicMock(**{"json.return_value": contenu(params) if callable(contenu) else contenu})

    @staticmethod
    def station(nom, **plus):
        return {"name": nom, "url_resolved": f"http://x.test/{len(nom)}", "codec": "MP3", "hls": 0, "countrycode": "FR",
                "tags": "rock", **plus}

    def test_podcasts(self):
        self.reponses["search"] = {"results": [
            {"collectionName": "Sans flux", "collectionId": 1},
            {"collectionName": "B", "collectionId": 2, "feedUrl": "https://x.test/b", "genreIds": ["1487", "26"],
             "genres": ["Histoire", "Podcasts"]}]}
        b = {"type": "podcast", "nom": "B", "url": "https://x.test/b", "id": 2, "styles": [["1487", "Histoire"]]}
        self.assertEqual([annuaires.chercher_annuaire("Podcast", "b") for _ in "12"], [[b], [b]])
        self.assertEqual(self.lire.call_count, 1)  # déjà cherché
        self.reponses["search"] = requests.ConnectionError()
        with self.assertRaisesRegex(OverDomoError, "annuaire"):
            annuaires.chercher_annuaire("Podcast", "autre")

    def test_radios(self):
        """Seulement ce qu'une enceinte sait lire, sans doublon, la région d'abord, et un serveur de secours."""
        self.reponses = {"all.api": requests.ConnectionError(), "de1.api": [
            self.station("Loin", countrycode="JP"), self.station("## Proche HD", codec="AAC+", tags="1980s,classic rock"),
            self.station("proche", countrycode="BE"), self.station("Ogg", codec="OGG"), self.station("Hls", hls=1),
            self.station(" "), self.station("Fichier", url_resolved="file:///c:/x")]}
        l = annuaires.chercher_annuaire("Radio", "x")
        self.assertEqual([(c["nom"], c["format"]) for c in l], [("Proche HD", "audio/aac"), ("Loin", "audio/mpeg")])
        self.assertEqual([annuaires.detail(c) for c in l], ["Rock, Années 80 · France", "Rock · JP"])

    def test_musique(self):
        self.reponses = {
            "search/artist": {"data": [{"name": "Téléphone", "id": 1}, {"name": "Lady Gaga", "id": 2}]},
            "search/track": {"data": [{"title": t, "id": i, "artist": {"name": "Téléphone", "id": 1}} for i, t in enumerate(("Cendrillon", "Cendrillon", "Ça"))]}}
        l = annuaires.chercher_annuaire("Musique", "telephone")
        self.assertEqual([(c["type"], c["nom"], annuaires.detail(c)) for c in l],
                         [("artiste", "Téléphone", "Artiste"), ("titre", "Cendrillon", "Téléphone"), ("titre", "Ça", "Téléphone")])

    def test_recherche_locale(self):
        def noms(categorie, texte):
            return [c["nom"] for c in annuaires.chercher(texte, annuaires.CATALOGUE[categorie])]

        self.assertEqual(noms("Podcast", "  HEURE  "), ["L'Heure du crime"])
        self.assertEqual(noms("Radio", "annees 80"), ["Années 80", "Nostalgie"])  # le nom, puis le style
        self.assertEqual(noms("Podcast", "histoire"), ["Le Cours de l'histoire", "Un jour dans l'histoire (RTBF)"])
        self.assertEqual((noms("Radio", ""), noms("Radio", "...")), ([], []))

    def test_catalogue(self):
        self.assertEqual(len(annuaires.CATALOGUE["Radio"]), len(ecoute.RADIOS) + len(ecoute.RADIOS_GOOGLE))
        for nom, choix in annuaires.CATALOGUE.items():
            self.assertEqual(len(set(map(annuaires.cle, choix))), len(choix))
            self.assertTrue(all(c["styles"] and annuaires.categorie(c) == nom for c in choix))

    def test_doublons(self):
        """Une même radio porte plusieurs noms ; la première garde sa place."""
        a, b, c = (annuaires._choix("radio", nom) for nom in ("Classic 21", "Autre", "RTBF Classic21"))
        self.assertEqual(annuaires.uniques([a, b, c]), [a, b])
        ancien = {**connu("FIP"), "url": "http://vieux.test", "styles": []}
        self.assertEqual(annuaires.actualiser([ancien, b]), [connu("FIP"), b])  # adresse remise à jour

    def test_propositions_podcasts(self):
        """Chaque style est représenté selon son poids, sans les favoris ni les doublons."""
        crime = {"type": "podcast", "nom": "Crime", "url": "u", "id": 1, "styles": [["1488", "Criminologie"]]}
        histoire = {**crime, "nom": "Histoire", "id": 2, "styles": [["1487", "Histoire"]]}
        self.reponses = {f"genre={style}": {"feed": {"entry": [{"id": {"attributes": {"im:id": str(i)}}} for i in l]}}
                         for style, l in (("1488", [1, 10, 11, 12, 13]), ("1487", [2, 10, 20, 21, 22]))}
        self.reponses["lookup"] = lambda p: {"results": [
            {"collectionName": f"P{i}", "collectionId": int(i), "feedUrl": f"https://x.test/{i}",
             "genreIds": ["1324", "26"], "genres": ["Culture", "Podcasts"]} for i in p["id"].split(",")]}
        with patch("overdomo.annuaires.PROPOSITIONS", 6):
            l = annuaires.propositions("Podcast", [crime, {**crime, "id": 3}, histoire])
        self.assertEqual(sorted(c["id"] for c in l), [10, 11, 12, 13, 20, 21])
        self.assertEqual([c["styles"][0][1] for c in l].count("Criminologie"), 4)
        self.assertEqual(l[0]["styles"][1], ["1324", "Culture"])
        self.assertEqual(annuaires.propositions("Podcast", []), annuaires.CATALOGUE["Podcast"])

    def test_propositions_radios(self):
        self.reponses["stations"] = lambda p: [self.station(f"{p['tag']} {i}", tags=p["tag"]) for i in range(3)]
        l = annuaires.propositions("Radio", [connu("Classic 21"), connu("Jazz")])
        self.assertEqual([c["nom"] for c in l[:4]], ["Rock", "jazz 0", "rock 0", "jazz 1"])
        self.assertEqual(annuaires.titre_propositions("Radio", [connu("Jazz")]), "Pour toi : Jazz")
        self.assertEqual(annuaires.propositions("Radio", []), annuaires.CATALOGUE["Radio"])

    def test_propositions_musique(self):
        proches = {"1": ["A", "Commun", "Moi 2"], "2": ["B", "Commun"]}
        self.reponses = {f"artist/{i}/related": {"data": [{"name": n, "id": 10 + len(n)} for n in l]} for i, l in proches.items()}
        self.reponses["chart"] = {"data": [{"name": "Du moment", "id": 9}]}
        artiste = annuaires._choix("artiste", "Moi 1", ident=1)
        titre = {**annuaires._choix("titre", "Chanson", ident=5), "artiste": "Moi 2", "artiste_id": 2}
        l = annuaires.propositions("Musique", [artiste, titre])
        self.assertEqual([(c["nom"], annuaires.detail(c)) for c in l],
                         [("Commun", "Proche de Moi 2"), ("A", "Proche de Moi 1"), ("B", "Proche de Moi 2")])
        self.assertEqual(annuaires.titre_propositions("Musique", [artiste, titre]), "Pour toi : proche de Moi 2, Moi 1")
        self.assertEqual([c["nom"] for c in annuaires.propositions("Musique", [])], ["Du moment"])
        # Même les favoris les plus anciens, dont on ne cherche plus les artistes proches, ne sont pas proposés.
        nombreux = [annuaires._choix("artiste", f"F{i}", ident=i) for i in range(20, 32)]
        self.reponses = {"/related": {"data": [{"name": n, "id": 9} for n in ("F20", "F31", "Nouveau")]}}
        self.assertEqual([c["nom"] for c in annuaires.propositions("Musique", nombreux)], ["Nouveau"])

    def test_composer(self):
        def titres(nom, ident, n):
            return {"data": [{"title": f"{nom} {i}", "id": ident * 100 + i, "artist": {"name": nom, "id": ident}} for i in range(n)]}

        def chanteurs(*idents):
            return [{"id": i, "nom": f"C{i}"} for i in idents]

        def compte(liste):
            return Counter(t["artiste_id"] for t in liste)

        invite = {"title": "Duo", "id": 7, "artist": {"name": "Invité", "id": 9}}
        self.reponses = {"artist/1/top": {"data": [invite, *titres("C1", 1, 99)["data"]]}, "artist/3/top": titres("C3", 3, 12)}
        self.reponses |= {f"artist/{i}/top": titres(f"C{i}", i, 100) for i in (2, *range(10, 20))}
        prefere = {**annuaires._choix("titre", "C2 99 (Remasterisé)", ident=99), "artiste": "C2", "artiste_id": 2, "choisi": True}
        ailleurs = {**annuaires._choix("titre", "Ailleurs", ident=8), "artiste": "Autre", "artiste_id": 0}
        l = annuaires.composer(chanteurs(1, 2, 3), [prefere, ailleurs])
        self.assertEqual(len(l), 200)
        self.assertEqual(len(set(map(annuaires.chanson, l))), len(l))
        self.assertEqual(compte(l), {1: 93, 2: 94, 3: 12, 0: 1})
        self.assertTrue(prefere in l and ailleurs in l)  # choisi un par un, ou d'un autre chanteur : il reste, sans sa copie
        self.assertEqual(len(annuaires.composer(chanteurs(2))), 100)
        self.assertEqual((annuaires.composer([]), annuaires.composer([], [ailleurs])), ([], [ailleurs]))

        l = annuaires.composer(chanteurs(*range(10, 20)))
        self.assertEqual(set(compte(l).values()), {20})
        self.assertLess(sum(t["id"] % 100 for t in l) / 200, 42)  # surtout les plus écoutés, sinon 49,5 en moyenne
        for artistes in (*itertools.permutations("AAABBC"), "AABB", "AAB", [t["artiste"] for t in l]):
            ordre = [t["artiste"] for t in annuaires._alterner([{"artiste": a} for a in artistes])]
            self.assertEqual(sorted(ordre), sorted(artistes))
            self.assertTrue(all(a != b for a, b in zip(ordre, ordre[1:])), ordre)
        self.assertEqual(len(annuaires._alterner([{"artiste": "A"}] * 3)), 3)
        self.assertEqual(annuaires.composer(chanteurs(*range(10, 20)), l), l)
        # Un chanteur de plus : les autres cèdent juste assez de place, et gardent leur ordre.
        suite = annuaires.composer(chanteurs(*range(10, 20), 2), l)
        restes = [t for t in suite if t["artiste_id"] != 2]
        self.assertEqual((len(suite), compte(suite)[2], restes), (200, 18, [t for t in l if t in restes]))
        self.assertLess(next(n for n, t in enumerate(suite) if t["artiste_id"] == 2), 15)  # glissés entre les autres
        autres = annuaires.composer(chanteurs(*range(10, 20)), l, autres=True)
        self.assertFalse(set(map(annuaires.chanson, autres)) & set(map(annuaires.chanson, l)))
        ecarte = annuaires.chanson(annuaires.composer(chanteurs(3))[0])
        self.assertNotIn(ecarte, map(annuaires.chanson, annuaires.composer(chanteurs(3), (), [list(ecarte)])))
        pleine = [{**ailleurs, "nom": f"T{i}"} for i in range(200)]
        self.assertEqual(annuaires.composer(chanteurs(1), pleine), pleine)

    def test_proches(self):
        """D'abord les artistes proches de plusieurs chanteurs de la playlist, sans ceux qui y sont déjà."""
        def artistes(*noms):
            return {"data": [{"name": n, "id": ord(n[0])} for n in noms]}

        self.reponses = {"artist/1/related": artistes("X", "Kyo", "Zaz"), "artist/2/related": artistes("Zaz", "Un"),
                         "search/artist": artistes("Kyo live", "Kyo"), f"artist/{ord('K')}/related": artistes("Zaz", "X", "Noé")}
        un, deux = {"id": 1, "nom": "Un"}, {"id": 2, "nom": "Deux"}
        lu = annuaires.titre_lu("Le Graal", "Kyo", "v")
        trouves = annuaires.proches([un, deux], [lu])
        self.assertEqual([(a["nom"], a["raison"]) for a in trouves], [
            ("Zaz", "Proche de Un, Deux"), ("X", "Proche de Un, Kyo"), ("Noé", "Proche de Kyo")])
        self.assertEqual(annuaires.proches([]), [])

    def test_trop_de_demandes(self):
        """L'annuaire qui refuse un instant n'est pas un chanteur sans titre."""
        refus = {"error": {"type": "Exception", "message": "Quota limit exceeded", "code": 4}}
        titres = {"data": [{"title": "T", "id": 5, "artist": {"name": "A", "id": 1}}]}
        with patch.object(annuaires.time, "sleep") as attendre, patch("overdomo.annuaires._lire", side_effect=[refus, titres]):
            self.assertEqual([t["nom"] for t in annuaires._titres_de(1)], ["T"])
            attendre.assert_called_once()
        with patch.object(annuaires.time, "sleep"), patch("overdomo.annuaires._lire", return_value=refus):
            with self.assertRaisesRegex(OverDomoError, "trop de demandes"):
                annuaires._titres_de(2)


class TestPlaylist(unittest.TestCase):
    def setUp(self):
        self.heure = 1000.0
        patch("overdomo.playlist.time.time", side_effect=lambda: self.heure).start()
        self.addCleanup(patch.stopall)
        self.p = Playlist(["a", "b", "c"])
        self.p.demande({"titre": "Avant", "position": 50})

    def voir(self, titre, position, duree=200, etat="PLAYING", apres=0):
        self.heure += apres
        return self.p.suivre({"titre": titre, "position": position, "duree": duree, "etat": etat})

    def test_enchainement(self):
        self.assertIsNone(self.voir("Avant", 52, apres=2))  # l'ancien titre joue encore
        self.assertIsNone(self.voir("A", 1, apres=2))
        self.assertIsNone(self.voir("A", 100, apres=99))
        self.assertIsNone(self.voir("A", 198, etat="PAUSED", apres=98))
        self.assertEqual(self.voir("A", 198), SUIVANT)

    def test_meme_titre_redemande(self):
        self.voir("Avant", 1, apres=2)
        self.assertEqual(self.voir("Avant", 199, apres=198), SUIVANT)

    def test_publicite_puis_titre(self):
        self.voir("Pub", 1, 20, apres=2)
        self.assertIsNone(self.voir("Pub", 19, 20, apres=18))
        self.assertIsNone(self.voir("A", 0, apres=2))
        self.assertIsNone(self.voir("A", 50, apres=50))

    def test_publicite_annoncee(self):
        """Sur le PC, les publicités sont reconnues : ni leur durée ni leur titre ne comptent."""
        self.p = Playlist(["a", "b"], marge=1)
        self.p.demande({"titre": "Avant", "position": 50})
        pub = {"titre": "Publicité", "position": 59, "duree": 60, "etat": "PLAYING", "pub": True}
        self.heure += 40
        self.assertIsNone(self.p.suivre(pub))
        self.assertIsNone(self.voir("A", 0, apres=1))
        self.assertIsNone(self.voir("A", 100, apres=100))
        self.assertIsNone(self.p.suivre(pub))
        self.assertIsNone(self.voir("A", 198, apres=120))
        self.assertEqual(self.voir("A", 199.2, apres=1), SUIVANT)

    def test_le_service_enchaine_seul(self):
        self.voir("A", 1, apres=2)
        self.voir("A", 190, apres=189)
        self.assertEqual(self.voir("Autre", 0, apres=8), SUIVANT)
        self.p.demande({"titre": "Autre", "position": 1})
        self.voir("Encore autre", 0, apres=1)
        self.assertIsNone(self.voir("B", 0, apres=2))  # notre titre arrive juste après l'enchaînement automatique

    def test_autre_ecoute_lancee(self):
        self.voir("A", 1, apres=2)
        self.voir("A", 60, apres=59)
        self.assertEqual(self.voir("Radio", 0, None, apres=1), INTERROMPUE)

    def test_arret(self):
        self.voir("A", 1, apres=2)
        self.voir("A", 60, apres=59)
        self.assertIsNone(self.voir(None, None, None, None, apres=1))  # coupure brève
        self.assertIsNone(self.voir("A", 62, apres=2))
        self.assertIsNone(self.voir(None, None, None, None, apres=1))
        self.assertEqual(self.voir(None, None, None, None, apres=6), INTERROMPUE)

    def test_fin_sans_enchainement(self):
        self.voir("A", 1, apres=2)
        self.voir("A", 190, apres=189)
        self.assertEqual(self.voir(None, None, None, "IDLE", apres=9), SUIVANT)

    def test_rien_ne_demarre(self):
        for attendu in (SUIVANT, SUIVANT, ECHEC):
            self.assertIsNone(self.voir(None, None, None, None, apres=10))
            self.assertEqual(self.voir(None, None, None, None, apres=20), attendu)
            self.p.demande({"titre": None, "position": None})


class TestSysteme(unittest.TestCase):
    def test_demarrage_avec_windows(self):
        """Dans une clé d'essai du registre, retirée ensuite."""
        base = r"Software\OverDomo-Essai"
        with patch.object(systeme, "RUN", base + r"\Run"), patch.object(systeme, "ACCORD", base + r"\Accord"):
            try:
                self.assertFalse(systeme.avec_windows())
                systeme.demarrer_avec_windows(True)
                self.assertTrue(systeme.avec_windows())
                with winreg.CreateKey(winreg.HKEY_CURRENT_USER, systeme.ACCORD) as k:  # refusé dans Windows
                    winreg.SetValueEx(k, systeme.NOM, 0, winreg.REG_BINARY, bytes([3]) + bytes(11))
                self.assertFalse(systeme.avec_windows())
                systeme.demarrer_avec_windows(True)
                self.assertTrue(systeme.avec_windows())
                systeme.demarrer_avec_windows(False)
                self.assertFalse(systeme.avec_windows())
            finally:
                for cle in (r"\Run", r"\Accord", ""):
                    try:
                        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, base + cle)
                    except FileNotFoundError:
                        pass

    def test_refus_administrateur(self):
        refus = OSError()
        refus.winerror = 1223
        with patch("os.startfile", side_effect=refus), patch.object(systeme, "demarrer_avec_windows") as run:
            with self.assertRaisesRegex(OverDomoError, "accord"):
                systeme.desinstaller()
        run.assert_not_called()


class TestOrdinateur(unittest.TestCase):
    """Avec le vrai lecteur de Windows, et un fichier silencieux."""

    def setUp(self):
        self.dossier = tempfile.TemporaryDirectory()
        self.addCleanup(self.dossier.cleanup)
        chemin = Path(self.dossier.name, "silence.wav")
        with wave.open(str(chemin), "wb") as f:
            f.setparams((1, 2, 8000, 0, "NONE", ""))
            f.writeframes(bytes(16000 * 60))
        self.media = {"nom": "Silence", "url": chemin.as_uri()}
        self.youtube = MagicMock(active=False, lancee=False)
        self.pc = Ordinateur({"volume": 0}, self.youtube)
        self.addCleanup(self.pc.arreter)
        if len(self.ailleurs(self.pc.sorties)) < 2:
            self.skipTest("aucune sortie audio")

    @staticmethod
    def ailleurs(faire, *args):
        """Hors du fil graphique, comme dans le programme."""
        with ThreadPoolExecutor(1) as fil:
            return fil.submit(faire, *args).result()

    def test_ecoute(self):
        pc = self.pc
        self.assertEqual((pc.etat()["etat"], pc.etat()["volume"]), ("IDLE", 0))
        with self.assertRaisesRegex(OverDomoError, "Rien n'est en cours"):
            self.ailleurs(pc.commander, "pc", "pause")
        self.ailleurs(pc.commander, "pc", "ecouter", self.media)
        etat = pc.etat()
        self.assertEqual((etat["etat"], etat["titre"], etat["deplacable"], round(etat["duree"])), ("PLAYING", "Silence", True, 60))
        self.ailleurs(pc.commander, "pc", "position", 30)
        self.ailleurs(pc.commander, "pc", "pause")
        for _ in range(100):
            if pc.etat()["etat"] == "PAUSED" and pc.etat()["position"] >= 30:
                break
            time.sleep(0.02)
        self.assertEqual(pc.etat()["etat"], "PAUSED")
        self.ailleurs(pc.choisir_sortie, ordinateur.WINDOWS)  # reprend au même endroit, toujours en pause
        self.assertGreaterEqual(round(pc.etat()["position"]), 30)
        self.ailleurs(pc.commander, "pc", "stop")
        self.assertEqual(pc.etat()["etat"], "IDLE")

    def test_echecs(self):
        for adresse in (self.media["url"].replace("silence", "absent"), "pas une adresse"):
            with self.assertRaisesRegex(OverDomoError, "Le PC n'a pas pu"):
                self.ailleurs(self.pc.commander, "pc", "ecouter", {"nom": "Rien", "url": adresse})
            self.assertEqual(self.pc.etat()["etat"], "IDLE")
        self.pc.sortie = {**ordinateur.WINDOWS, "id": "x", "nom": "Casque"}
        self.assertRegex(self.pc._expliquer(0xC00D4E85 - 2**32), "« Casque » ne répond pas")  # code reçu en négatif
        self.pc.sortie = ordinateur.WINDOWS
        self.ailleurs(self.pc.commander, "pc", "ecouter", self.media)
        with self.assertRaises(OverDomoError):
            self.ailleurs(self.pc.choisir_sortie, {"id": "inconnue", "nom": "Casque", "detail": "", "casque": True})
        self.assertEqual(self.pc.sortie, ordinateur.WINDOWS)  # l'écoute continue sur l'ancienne sortie
        self.assertEqual(self.pc.etat()["etat"], "PLAYING")

    def test_arret_pendant_le_demarrage(self):
        """Le dernier choix gagne : un arrêt ou une autre écoute abandonne celle qui démarre, sans erreur."""
        autre = {**self.media, "nom": "Autre"}
        for suite, attendu in ((("stop",), ("IDLE", None)), (("ecouter", autre), ("PLAYING", "Autre"))):
            for delai in (0, 0.03, 0.1):
                with ThreadPoolExecutor(2) as fils:
                    premiere = fils.submit(self.pc.commander, "pc", "ecouter", self.media)
                    time.sleep(delai)
                    fils.submit(self.pc.commander, "pc", *suite).result()
                    premiere.result()
                etat = self.pc.etat()
                self.assertEqual((etat["etat"], etat["titre"]), attendu)

    def test_musique(self):
        """YouTube Music remplace le lecteur de Windows, puis reçoit les commandes à sa place, une fois le son lancé."""
        pc, y = self.pc, self.youtube
        self.ailleurs(pc.commander, "pc", "ecouter", self.media)
        y.arreter.assert_called_once()
        pc.jouer_musique("Le Graal", "Kyo", True)
        self.assertEqual((pc.etat()["etat"], y.jouer.call_args.args[:3]), ("IDLE", ("Le Graal", "Kyo", True)))
        y.active, y.etat.return_value = True, {"etat": "BUFFERING", "titre": "Kyo · Le Graal"}
        self.assertEqual((pc.etat()["titre"], pc.etat()["volume"]), ("Kyo · Le Graal", 0))
        casque = {"id": "c", "nom": "Corsair", "detail": "Casque", "casque": True}
        pc.commander("pc", "volume", 12)
        pc.commander("pc", "muet", True)
        pc.commander("pc", "suivant")
        pc.choisir_sortie(casque)
        y.commander.assert_not_called()  # le titre charge : tout sera réglé juste avant le son
        y.lancee = True
        y.jouer.call_args.args[3]()
        y.commander.assert_called_once_with("volume", 12)
        y.couper.assert_called_once_with(True)
        y.sortir_sur.assert_called_once_with(["Corsair", "Casque"])
        pc.commander("pc", "suivant")
        y.commander.assert_called_with("suivant", None)
        y.sortir_sur.return_value = False
        with self.assertRaisesRegex(OverDomoError, "« Yeti » ne répond pas"):
            pc.choisir_sortie({**casque, "nom": "Yeti"})
        self.assertEqual(pc.sortie, casque)
        y.sortir_sur.return_value = True
        pc.choisir_sortie(ordinateur.WINDOWS)
        y.sortir_sur.assert_called_with([])

    def test_noms_des_sorties(self):
        for nom, attendu in (("Haut-parleurs (Yeti Classic)", ("Yeti Classic", "Haut-parleurs", False)),
                             ("Oreillette de casque (CORSAIR (R) VOID)", ("CORSAIR (R) VOID", "Oreillette de casque", True)),
                             ("27M2N3200 (NVIDIA Audio)", ("27M2N3200", "NVIDIA Audio", False)), ("Écran", ("Écran", "", False))):
            s = ordinateur.decrire("x", nom)
            self.assertEqual((s["nom"], s["detail"], s["casque"]), attendu)


class TestYouTube(unittest.TestCase):
    def setUp(self):
        self.y = youtube.YouTube(Path("inutile"))
        self.y.attacher(object(), lambda faire: faire())
        self.y._page = MagicMock()
        self.pistes, self.ordre, self.y._recu = [], [], {}
        self.y._js = lambda code: self.pistes if code is youtube._PISTES else self.ordre.append(code)
        self.y._naviguer = lambda adresse: (self.ordre.append(adresse), self.y._recu.update(pret=True, pause=False))

    @staticmethod
    def piste(titre, detail, ident="x", officiel=True):
        return {"titre": titre, "detail": detail, "id": ident, "officiel": officiel}

    def test_choisir(self):
        pistes = [self.piste("Never Gonna Give You Up", "Titre • Rick Astley", "1"),
                  self.piste("Together Forever (Live)", "Rick Astley • 7:28", "2", False),
                  self.piste("Together Forever (Lover's Leap Extended Mix)", "Rick Astley • 5:40", "3"),
                  self.piste("Together Forever", "Rick Astley • 3:26", "4")]
        for titre, artiste, exact, attendu in (
                ("Together Forever", "Rick Astley", True, "4"), ("Together Forever (Remastered)", "rick astley", True, "4"),
                ("", "Rick Astley", True, "1"), ("Together Forever", "Kyo", False, None), ("Together", "Rick Astley", True, None),
                ("Together", "Rick Astley", False, "4"), ("together rick astley", "", True, "3"), ("Absent", "", False, None)):
            piste = youtube.choisir(pistes, titre, artiste, exact)
            self.assertEqual(piste and piste["id"], attendu, (titre, artiste, exact))

    def test_jouer(self):
        """Le son n'est rendu qu'une fois le volume et la sortie choisis."""
        self.pistes = [self.piste("La Quête", "Orelsan • 3:55", "abc")]
        self.assertEqual(self.y.jouer("La Quête", "Orelsan", True, lambda: self.ordre.append("régler")), "La Quête")
        self.assertEqual(self.ordre[0], "https://music.youtube.com/search?q=La%20Qu%C3%AAte%20Orelsan")
        self.assertEqual(self.ordre[1], "https://music.youtube.com/watch?v=abc&list=RDAMVMabc")
        self.assertIn("seekTo(0", self.ordre[2])
        self.assertEqual((self.ordre[3], self.y._page.is_muted, self.y.lancee), ("régler", True, True))
        self.y._noter({"pret": True, "pause": False, "titre": "La Quête", "artiste": "Orelsan", "position": 3, "duree": 235})
        etat = self.y.etat()
        self.assertEqual((etat["etat"], etat["titre"], etat["deplacable"]), ("PLAYING", "Orelsan · La Quête", True))
        self.y._noter({"pret": True, "pause": True, "pub": True, "titre": "Lessive", "duree": 15})
        etat = self.y.etat()
        self.assertEqual((etat["etat"], etat["titre"], etat["deplacable"], etat["pub"]), ("PAUSED", "Publicité", False, True))
        self.y.arreter()
        self.assertFalse(self.y.active)
        self.y._page.navigate.assert_called_with("about:blank")

    def test_echecs(self):
        with patch.object(youtube, "PATIENCE", 0.2):
            with self.assertRaisesRegex(youtube.Introuvable, "pas trouvé « Absent »"):
                self.y.jouer("Absent", "Kyo", False, None)
            self.pistes = [self.piste("Le Graal", "Kyo")]
            self.y._naviguer = lambda _: None
            with self.assertRaisesRegex(youtube.Introuvable, "pas pu lancer « Le Graal »"):
                self.y.jouer("Le Graal", "Kyo", False, None)
        self.assertFalse(self.y.active)

    def test_video_a_defaut_de_titre_officiel(self):
        """Le filtre « Titres » retire les vidéos : celles déjà vues servent encore."""
        def js(code):
            if code is youtube._PISTES:
                return self.pistes
            self.pistes = [self.piste("Mauvais rêve", "Hoshi", "2")]
            return True
        self.y._js, self.y._demande = js, 1
        self.pistes = [self.piste('Hoshi - " Ta marinière "', "Une chaîne", "1", False)]
        with patch.object(youtube.time, "time", side_effect=itertools.count()), patch.object(youtube.time, "sleep"):
            self.assertEqual(self.y._chercher(1, "Ta marinière", "Hoshi")["id"], "1")

    def test_arret_pendant_la_recherche(self):
        regler = MagicMock()
        self.y._naviguer = lambda _: self.y.arreter()
        self.assertEqual(self.y.jouer("Le Graal", "Kyo", False, regler), "")
        regler.assert_not_called()

    def test_question_de_youtube(self):
        """Une question sur les cookies est montrée à l'utilisateur, jamais acceptée à sa place."""
        del self.y._naviguer
        self.y._hote = MagicMock(visible=False)
        def arriver(adresse, reussie=True):
            self.y._page.navigate.side_effect = lambda _: (setattr(self.y._page, "source", adresse), self.y._arrivee(reussie))
        arriver("https://consent.youtube.com/m?continue=x")
        self.y._hote.montrer.side_effect = lambda: setattr(self.y._hote, "visible", True)
        with self.assertRaisesRegex(OverDomoError, "une question pour toi"):
            self.y.jouer("Le Graal", "Kyo", False, None)
        self.assertEqual((self.y._hote.montrer.call_count, self.y._page.navigate.call_count), (1, 1))  # la question reste affichée
        self.y._hote.visible = False
        arriver("https://music.youtube.com/", False)  # pas d'Internet
        with self.assertRaisesRegex(OverDomoError, "ne répond pas"):
            self.y.jouer("Le Graal", "Kyo", False, None)


    def test_trouver(self):
        """Cherche un titre sans le jouer, puis referme la page, sauf si elle pose une question."""
        self.pistes = [self.piste("La Quête", "Orelsan • 3:55", "abc")]
        self.assertEqual(self.y.trouver("La Quête", "Orelsan"), "abc")
        self.assertEqual(self.ordre, ["https://music.youtube.com/search?q=La%20Qu%C3%AAte%20Orelsan"])
        with patch.object(youtube, "PATIENCE", 0.2):
            self.assertIsNone(self.y.trouver("La Quête", "Kyo"))
        with patch.object(self.y, "fermer") as fermer:
            for visible in (True, False):
                self.y._hote = MagicMock(visible=visible)
                fermer.assert_not_called()
                self.y.liberer()
            fermer.assert_called_once()
        self.assertFalse(self.y.active)

    def test_video_connue(self):
        """Un titre déjà trouvé se lance sans être cherché de nouveau."""
        self.assertEqual(self.y.jouer("La Quête", "Orelsan", False, lambda: None, "abc"), "La Quête")
        self.assertEqual(self.ordre[0], "https://music.youtube.com/watch?v=abc")
        self.assertTrue(self.y._page.is_muted)


class FauxYouTube:
    """L'accès officiel de YouTube : {id: [snippet, accès, [(place, vidéo)]]}. La vidéo « v » s'y appelle « Titre v », de Kyo."""

    def __init__(self, **playlists):
        self.listes, self.demandes, self.refus, self.numero, self.absentes = {}, [], [], 0, ""
        for nom, videos in playlists.items():
            ident = self.post_playlists({}, {"snippet": {"title": nom, "description": "À moi"}, "status": {"privacyStatus": "private"}})["id"]
            for v in videos:
                self.ajouter(ident, v)

    def __call__(self, methode, adresse, params, json, headers, timeout):
        quoi = adresse.rsplit("/", 1)[1]
        self.demandes.append(f"{methode} {quoi}")
        refus = self.refus.pop(0) if self.refus else None  # refus prévus ; None laisse passer
        cible = (params.get("playlistId") or (json or {}).get("snippet", {}).get("playlistId") or (json or {}).get("id")
                 or quoi == "playlists" and methode == "DELETE" and params["id"])
        if not refus and cible and cible not in self.listes:
            refus = 404, "playlistNotFound"
        if refus:
            return MagicMock(ok=False, status_code=refus[0], **{"json.return_value": {"error": {"errors": [{"reason": refus[1]}]}}})
        reponse = getattr(self, f"{methode.lower()}_{quoi}")(params, json)
        return MagicMock(ok=True, content=b"x" if reponse else b"", **{"json.return_value": reponse})

    def _page(self, elements, params):
        debut = int(params.get("pageToken", 0))
        return {"items": elements[debut:debut + 2], **({"nextPageToken": str(debut + 2)} if debut + 2 < len(elements) else {})}

    def get_playlists(self, params, _):
        return self._page([{"id": i, "snippet": s, "status": {"privacyStatus": a}, "contentDetails": {"itemCount": len(e)}}
                           for i, (s, a, e) in self.listes.items() if params.get("id", i) == i], params)

    def post_playlists(self, _, json):
        self.numero += 1
        self.listes[f"PL{self.numero}"] = [json["snippet"], json["status"]["privacyStatus"], []]
        return {"id": f"PL{self.numero}"}

    def put_playlists(self, _, json):
        self.listes[json["id"]][:2] = json["snippet"], json["status"]["privacyStatus"]
        return {"id": json["id"]}

    def delete_playlists(self, params, _):
        del self.listes[params["id"]]

    def get_playlistItems(self, params, _):
        return self._page([{"id": e, "snippet": {"title": f"Titre {v}", "resourceId": {"videoId": v},
                                                 **({} if v in self.absentes else {"videoOwnerChannelTitle": "Kyo - Topic"})}}
                           for e, v in self.listes[params["playlistId"]][2]], params)

    def post_playlistItems(self, _, json):
        s = json["snippet"]
        return {"id": self.ajouter(s["playlistId"], s["resourceId"]["videoId"], s.get("position"))}

    def ajouter(self, ident, video, place=None):
        self.numero += 1
        liste = self.listes[ident][2]
        liste.insert(len(liste) if place is None else place, (f"E{self.numero}", video))
        return f"E{self.numero}"

    def delete_playlistItems(self, params, _):
        for liste in self.listes.values():
            liste[2] = [e for e in liste[2] if e[0] != params["id"]]

    def noms(self):
        return [s["title"] for s, *_ in self.listes.values()]

    def videos(self, nom):
        return "".join(v for s, _, e in self.listes.values() if s["title"] == nom for _, v in e)


def des_titres(noms, artiste="A", ident=1):
    return [{**annuaires._choix("titre", n, ident=ord(n[0])), "artiste": artiste, "artiste_id": ident} for n in noms]


class TestCollection(unittest.TestCase):
    """La page cachée trouve la vidéo « a » pour le titre « a »."""

    def setUp(self):
        self.compte, self.page, self.yt = MagicMock(expire=False), MagicMock(), FauxYouTube()
        self.page.trouver.side_effect = lambda nom, artiste: None if nom in self.introuvables else nom
        self.introuvables = ""
        patch("overdomo.collection.requests.request", lambda *a, **k: self.yt(*a, **k)).start()
        self.sleep = patch("overdomo.collection.time.sleep").start()
        self.addCleanup(patch.stopall)
        self.addCleanup(lambda: [(config.DOSSIER / f).unlink(missing_ok=True) for f in ("playlists.json", "playlist.json", "import.json")])
        self.c = Collection(self.compte, self.page)

    def fiche(self, noms, nom="Route"):
        f = self.c.nouvelle()
        f |= {"nom": nom, "titres": des_titres(noms)}
        self.c.garder(f)
        return f

    def envoyer(self, f):
        self.c.demander_envoi(f)
        self.assertIs(self.c.a_envoyer(), f)
        self.assertIsNone(self.c.a_envoyer())  # une seule à la fois
        return self.c.envoyer(f)

    def vieillir(self, *fiches):
        """Comme si le dernier changement datait de plus de deux minutes."""
        for f in fiches or self.c.fiches:
            f["change"] = 0

    def noms(self, f):
        return "".join(t["nom"].removeprefix("Titre ") for t in f["titres"])

    def test_creer_et_mettre_a_jour(self):
        self.introuvables = "b"
        f = self.fiche("abcd")
        self.assertEqual(self.c.changements(f), 5)
        self.assertTrue(self.envoyer(f))
        self.assertEqual((self.yt.videos("Route"), self.yt.listes["PL1"][1], f["envoi"], self.c.changements(f)), ("acd", "private", False, 0))
        self.assertEqual([t["nom"] for t in self.c.bilan(f)[2]], ["b"])
        self.assertIsNone(self.c.a_envoyer())
        self.page.liberer.assert_called()

        self.c = Collection(self.compte, self.page)  # tout est gardé d'une fois à l'autre
        f, = self.c.fiches
        self.assertEqual(self.c.changements(f), 0)
        f["titres"] = des_titres("xa") + des_titres("yd")
        f |= {"nom": "Vacances", "acces": "public"}
        self.assertEqual(self.c.changements(f), 4)
        self.yt.demandes.clear()
        self.page.trouver.reset_mock()
        self.assertTrue(self.envoyer(f))
        self.assertEqual((self.yt.videos("Vacances"), self.yt.listes["PL1"][1]), ("xayd", "public"))  # à leur place
        self.assertEqual(self.yt.listes["PL1"][0]["description"], "Créée avec OverDomo.")
        self.assertEqual([c.args[0] for c in self.page.trouver.call_args_list], ["x", "y"])
        self.assertEqual(sum(d.split()[0] != "GET" for d in self.yt.demandes), 4)  # rien de plus que nécessaire

    def test_nom_par_defaut(self):
        f = self.c.nouvelle()
        self.assertEqual(self.c.nom(f), "Nouvelle playlist")
        for i, nom in enumerate("ABCD"):
            self.assertTrue(self.c.basculer_chanteur(f, {**annuaires._choix("artiste", nom, ident=i), "raison": "?"}))
        self.assertEqual((self.c.nom(f), f["chanteurs"][0], self.c.fiches), ("A, B, C", {"id": 0, "nom": "A"}, [f]))
        self.envoyer(f)
        self.assertEqual(self.yt.noms(), ["A, B, C"])

    def test_chanteurs(self):
        f = self.c.nouvelle()
        un, deux = {"id": 1, "nom": "Un"}, {"id": 2, "nom": "Deux"}
        self.c.basculer_chanteur(f, un)
        with patch.object(annuaires, "composer", return_value=des_titres("ab")) as composer:
            self.c.composer(f)
            composer.assert_called_once_with([un], [], [], False)

            def pendant(chanteurs, titres, ecartes, autres):  # un second chanteur est choisi pendant la recherche
                if len(chanteurs) == 1:
                    self.c.basculer_chanteur(f, deux)
                return [*titres, *des_titres("c", ident=2)]
            composer.side_effect = pendant
            self.c.composer(f)
        self.assertEqual((f["chanteurs"], self.noms(f), self.c.en_composition), ([un, deux], "abc", None))
        self.assertFalse(self.c.basculer_chanteur(f, un))
        self.assertEqual((f["chanteurs"], self.noms(f)), ([deux], "c"))
        self.c.ajouter(f, des_titres("z")[0])
        self.assertTrue(f["titres"][-1]["choisi"])
        self.c.retirer(f, f["titres"][-1])
        self.assertEqual((self.noms(f), f["ecartes"]), ("c", [["z", "a"]]))
        self.c.ajouter(f, des_titres("z")[0])
        self.assertEqual((self.noms(f), f["ecartes"]), ("cz", []))

    def test_playlists_du_compte(self):
        """Celles faites sur YouTube s'ouvrent et se changent comme les autres."""
        self.yt = FauxYouTube(Route="abcde", Calme="xy")
        ici = self.fiche("m", "Ici")
        self.c.lire_listes()
        self.assertEqual([(f["nom"], f["lue"], f["nombre"]) for f in self.c.fiches], [("Ici", True, 0), ("Route", False, 5), ("Calme", False, 2)])
        route, calme = self.c.fiches[1:]
        self.yt.absentes = "c"
        self.c.relire(route)
        self.assertEqual((self.noms(route), route["titres"][0]["artiste"], self.c.changements(route)), ("abde", "Kyo", 0))
        self.c.retirer(route, route["titres"][1])
        self.c.ajouter(route, des_titres("g")[0])
        self.assertTrue(self.envoyer(route))
        self.assertEqual(self.yt.videos("Route"), "acdeg")  # la vidéo indisponible n'est pas à nous : elle reste
        self.assertEqual(self.yt.listes["PL1"][0]["description"], "À moi")
        self.assertEqual(self.yt.videos("Calme"), "xy")

        del self.yt.listes["PL1"]  # supprimées ailleurs
        self.vieillir()
        self.c.lire_listes()
        self.assertEqual([f["nom"] for f in self.c.fiches], ["Ici", "Calme"])
        ici["chanteurs"] = [{"id": 1, "nom": "A"}]
        self.envoyer(ici)
        autre, self.yt = self.yt, FauxYouTube()  # un autre compte est connecté…
        self.vieillir()
        self.c.lire_listes()
        self.assertEqual([(f["nom"], f["youtube"], self.noms(f)) for f in self.c.fiches], [("Ici", None, "m")])
        self.yt = autre  # … puis le bon revient
        self.c.lire_listes()
        self.assertEqual([(f["nom"], bool(f["youtube"])) for f in self.c.fiches], [("Ici", True), ("Calme", True)])
        self.c.relire(ici)
        self.assertEqual((self.noms(ici), self.c.changements(ici)), ("m", 0))

    def test_changee_sur_le_telephone(self):
        f = self.fiche("abcd")
        self.envoyer(f)
        self.yt.listes["PL1"][2] = [e for e in self.yt.listes["PL1"][2] if e[1] != "b"][::-1]  # b retiré, et l'ordre changé
        self.yt.ajouter("PL1", "t")
        self.yt.listes["PL1"][0] = {"title": "Du téléphone"}
        self.c.relire(f)
        self.assertEqual(self.noms(f), "abcd")  # trop tôt : YouTube peut encore montrer la playlist d'avant
        self.vieillir()
        f["titres"] = [*f["titres"][:3], *des_titres("n"), *f["titres"][3:]]  # n : pas encore envoyé
        self.c.relire(f)
        self.c.lire_listes()
        self.assertEqual((f["nom"], self.noms(f), f["ecartes"]), ("Du téléphone", "dcnat", [["b", "a"]]))
        f["nom"] = "D'ici"
        self.yt.listes["PL1"][0] = {"title": "Encore"}
        self.c.lire_listes()
        self.assertEqual(f["nom"], "D'ici")  # changé des deux côtés : le nom d'ici l'emporte
        self.assertTrue(self.envoyer(f))
        self.assertEqual(self.yt.videos("D'ici"), "dcnat")

    def test_limite_du_jour(self):
        """L'envoi s'arrête, puis reprend tout seul après la remise à zéro, même dans un autre OverDomo."""
        f = self.fiche("abc")
        self.yt.refus = [None, None, (403, "quotaExceeded")]
        with self.assertRaisesRegex(OverDomoError, "demain après 9 h"):
            self.envoyer(f)
        self.assertEqual((self.yt.videos("Route"), f["envoi"], self.c.a_envoyer()), ("a", True, None))
        self.assertTrue(0 < self.c.reprise - time.time() <= 86400)
        self.assertEqual(time.gmtime(self.c.reprise)[3:5], (8, 5))
        self.c.relire(f)  # ne demande rien
        self.c.lire_listes()
        self.assertEqual(len(self.yt.demandes), 3)
        c = Collection(self.compte, self.page)
        f = c.a_envoyer()
        self.assertTrue(c.envoyer(f))
        self.assertEqual(self.yt.videos("Route"), "abc")

    def test_pannes(self):
        f = self.fiche("abcde")
        with patch("overdomo.collection.requests.request", side_effect=requests.ConnectionError):
            with self.assertRaisesRegex(OverDomoError, "ne répond pas"):
                self.envoyer(f)
        self.assertEqual((f["envoi"], self.c.a_envoyer()), (True, None))  # nouvel essai un peu plus tard
        self.c.reprise = 0
        self.yt.refus = [None, (409, "SERVICE_UNAVAILABLE"), None, (404, "videoNotFound")]
        self.assertTrue(self.c.envoyer(self.c.a_envoyer()))
        self.assertEqual(self.yt.videos("Route"), "acde")  # « b » est refusé, la suite continue
        self.assertEqual([t["nom"] for t in self.c.bilan(f)[2]], ["b"])
        f["titres"] = des_titres("xyacde")
        self.yt.refus = [None, (400, "manualSortRequired")]  # YouTube trie cette playlist lui-même
        self.assertTrue(self.envoyer(f))
        self.assertEqual(self.yt.videos("Route"), "acdexy")

        f = self.fiche("fghij", "Refusée")
        self.yt.refus = [None, *[(404, "videoNotFound")] * 3]
        with self.assertRaisesRegex(OverDomoError, "videoNotFound"):
            self.envoyer(f)
        self.assertFalse(f["envoi"])

        f = self.fiche("k", "Expirée")
        self.yt.refus = [(401, "authError")]
        with self.assertRaisesRegex(OverDomoError, "expiré"):
            self.envoyer(f)
        self.assertEqual((f["envoi"], self.compte.expire), (True, True))  # elle partira une fois le compte reconnecté
        self.compte.expire, self.compte.connecte.return_value = False, False
        self.assertIsNone(self.c.a_envoyer())

    def test_arreter(self):
        f = self.fiche("abc")
        self.page.trouver.side_effect = lambda nom, _: self.c.arreter(f) if nom == "b" else nom
        self.assertFalse(self.envoyer(f))
        self.assertEqual((self.yt.videos("Route"), self.c.bilan(f)[2]), ("a", []))  # b n'est pas « introuvable » pour autant
        self.page.arreter.assert_called()

        def fermer(nom, _):
            self.c.fermer()
        self.page.trouver.side_effect = fermer
        self.assertFalse(self.envoyer(f))
        self.assertTrue(f["envoi"])  # OverDomo se ferme : la suite au prochain démarrage
        self.assertTrue(config.lire("playlists.json")["fiches"][0]["envoi"])

    def test_modifiee_pendant_l_envoi(self):
        f = self.fiche("abc")

        def trouver(nom, _):
            if nom == "b":
                f["titres"] = des_titres("cz")
            return nom
        self.page.trouver.side_effect = trouver
        self.assertTrue(self.envoyer(f))
        self.assertEqual(self.yt.videos("Route"), "cz")

    def test_disparue_et_supprimer(self):
        f = self.fiche("ab")
        self.envoyer(f)
        self.yt.listes.clear()
        self.vieillir()
        with self.assertRaisesRegex(OverDomoError, "n'est plus dans ton compte"):
            self.envoyer(f)
        self.assertEqual((f["youtube"], f["envoi"], self.noms(f)), (None, False, "ab"))
        self.assertTrue(self.envoyer(f))  # demandé une seconde fois : elle est recréée
        self.assertEqual(self.yt.videos("Route"), "ab")
        self.c.supprimer(f)
        self.assertEqual((self.yt.listes, self.c.fiches), ({}, []))
        f = self.fiche("ab")
        self.envoyer(f)
        self.yt.refus = [(403, "forbidden")]
        with self.assertRaises(Refus):
            self.c.supprimer(f)
        self.assertEqual(self.c.fiches, [f])

    def test_deux_titres_pour_une_video(self):
        f = self.fiche("ab")
        self.page.trouver.side_effect = lambda *_: "v"
        self.assertTrue(self.envoyer(f))
        self.assertEqual((self.yt.videos("Route"), self.c.changements(f)), ("v", 0))
        self.vieillir()
        self.c.relire(f)
        self.assertEqual(self.noms(f), "a")

    def test_ancienne_version(self):
        """« Ma playlist » et sa copie continuent, sans rien renvoyer."""
        config.ecrire(config.DOSSIER / "playlist.json", json.dumps({"chanteurs": [1, 2], "titres": des_titres("abc")}))
        config.ecrire(config.DOSSIER / "import.json", json.dumps({
            "nom": "À moi", "playlist": "PL1", "mis": ["a", "c"], "ids": {"a de A": "a", "b de A": None, "c de A": "c"}}))
        self.yt = FauxYouTube(**{"À moi": "ac"})
        self.c = Collection(self.compte, self.page)
        self.c.lire_listes()
        f, = self.c.fiches
        self.c.relire(f)
        self.assertEqual((f["nom"], f["chanteurs"], self.noms(f), self.c.changements(f)), ("À moi", [{"id": 1, "nom": "A"}], "abc", 0))
        self.assertTrue((config.DOSSIER / "playlists.json").exists())


class TestFenetre(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Sans mainloop, une image de Tk libérée par le ramasse-miettes dans une tâche de fond bloquerait cette tâche.
        gc.disable()
        cls.addClassCleanup(gc.enable)

    def setUp(self):
        self.assistant, self.enceintes, self.maj = MagicMock(), MagicMock(), MagicMock(disponible=None)
        self.assistant.connecte.return_value, self.assistant.expire = True, False
        self.assistant.compte.return_value = "moi@exemple.test"
        self.enceintes.lister.return_value = [{
            "id": "u1", "nom": "Salon", "modele": "Nest", "pret": True, "volume": 42, "muet": True,
            "etat": "PAUSED", "titre": "Morceau", "suivant": True, "precedent": False, "deplacable": True,
            "position": 60.0, "duree": 240.0}]
        config.enregistrer({**config.DEFAUT, "appareils": ap.lire_page(PAGE)})
        self.reponses = {"est-ce que la lumière est allumée ?": "Divan est allumé. Et 2 lumières sont éteintes"}
        self.assistant.dire.side_effect = lambda q, langue=None: self.reponses.get(q, "D'accord")
        vider_annuaires()
        self.annuaire = patch("overdomo.annuaires._lire", return_value={}).start()  # jamais d'Internet dans les tests
        self.addCleanup(patch.stopall)
        self.pc = MagicMock(sortie=ordinateur.WINDOWS)
        self.pc.etat.return_value = Ordinateur({}, MagicMock(active=False)).etat()
        self.pc.reglages.return_value = {"sortie": ordinateur.WINDOWS, "volume": 50}
        self.son = MagicMock(expire=False)
        self.son.enregistre.return_value = self.son.connecte.return_value = self.son.permet.return_value = False
        self.son.compte.return_value = ""
        self.collection = Collection(self.son, MagicMock())
        self.f = Fenetre(self.assistant, self.enceintes, self.pc, self.maj, self.collection)
        self.f.withdraw()
        self.messages, dire = [], self.f.dire
        self.f.dire = lambda texte, erreur=False: (self.messages.append(texte), dire(texte, erreur))[1]
        self.erreurs = []  # Tk avale les erreurs des clics et des dessins : on les retient
        self.f.report_callback_exception = lambda *e: self.erreurs.append("".join(traceback.format_exception(*e)))

    def tearDown(self):
        self.assertEqual(self.erreurs, [])
        if self.f._ouverte():
            self.f.destroy()
        for fichier in ("config.json", "playlists.json"):
            Path(config.DOSSIER, fichier).unlink(missing_ok=True)
        del self.f
        gc.collect()

    def attendre(self, condition):
        fin = time.time() + 5
        while not condition():
            self.assertLess(time.time(), fin, f"délai dépassé ; derniers messages : {self.messages[-6:]}")
            self.f.update()
            time.sleep(0.01)

    def boutons(self, parent):
        for e in parent.winfo_children():
            if isinstance(e, (ctk.CTkButton, Bouton)):
                yield e.cget("text"), e
            yield from self.boutons(e)

    def enfants(self, parent):
        for e in parent.winfo_children():
            yield e
            yield from self.enfants(e)

    def etat(self, piece, nom):
        return {True: "Allumé", False: "Éteint", None: ""}[self.f._objets[piece, nom].allume]

    def appareil(self, nom):
        return next(a for a in self.f._appareils if a["nom"] == nom)

    def test_lumieres(self):
        self.attendre(lambda: self.etat("Salon", "Divan") == "Allumé")
        self.assertEqual(self.etat("Bureau", "Bureau"), "Éteint")
        self.assertEqual(self.dits().count((ap.RESUMES[ap.LUMIERE],)), 1)
        self.assertFalse(any("Divan" in d[0] for d in self.dits()))  # une seule question pour toutes
        self.f._objets["Bureau", "Bureau"].basculer()
        self.attendre(lambda: self.etat("Bureau", "Bureau") == "Allumé")
        self.attendre(lambda: ("allume la lumière Bureau",) in self.dits())
        self.reponses["éteins Divan"] = "Désolé, Divan est indisponible."
        self.f._objets["Salon", "Divan"].basculer()
        self.assertEqual(self.etat("Salon", "Divan"), "Éteint")  # montré sans attendre Google…
        self.attendre(lambda: "n'a pas pu éteindre : Divan" in self.f.message.cget("text"))
        self.assertEqual(self.etat("Salon", "Divan"), "Allumé")  # … puis corrigé quand il refuse

    def test_page_systeme(self):
        with patch.object(systeme, "installe", return_value=True), patch.object(systeme, "avec_windows", return_value=False), \
                patch.object(systeme, "desinstaller") as desinstaller, patch.object(self.f, "_question", return_value=False) as question:
            self.f._aller("Système")
            boutons = dict(self.boutons(self.f.page))
            self.maj.verifier.return_value = None
            boutons["Rechercher une mise à jour"].invoke()
            self.attendre(lambda: "à jour" in self.f.message.cget("text"))
            boutons["Désinstaller OverDomo…"].invoke()
            desinstaller.assert_not_called()
            question.return_value = True
            desinstaller.side_effect = OverDomoError("Windows n'a pas reçu ton accord.")
            boutons["Désinstaller OverDomo…"].invoke()
            self.assertTrue(self.f._ouverte())
            self.assertIn("accord", self.messages[-1])
            desinstaller.side_effect = None
            boutons["Désinstaller OverDomo…"].invoke()
            self.assertFalse(self.f._ouverte())

    def test_page_systeme_non_installe(self):
        self.f._aller("Système")
        self.assertEqual({t: b.cget("state") for t, b in self.boutons(self.f.page)},
                         {"Rechercher une mise à jour": "disabled", "Désinstaller OverDomo…": "disabled"})

    def test_mise_a_jour_proposee_au_demarrage(self):
        with patch.object(self.f, "_question", return_value=False) as question:
            self.maj.disponible = {"version": "9.0.0", "notes": "Du neuf", "proposer": True}
            self.attendre(lambda: question.called)
            self.assertIn("Du neuf", question.call_args.args[1])
            self.maj.installer.assert_not_called()
            self.attendre(lambda: self.f.c_maj.winfo_manager())  # refusée : le bandeau reste
            fin = time.time() + 0.6
            while time.time() < fin:
                self.f.update()
            question.assert_called_once()

    def test_piece_en_meme_temps(self):
        lampes = [{"nom": f"L{i}", "piece": "Z", "type": ap.LUMIERE, "hors_ligne": False} for i in range(6)]
        self.attendre(lambda: self.etat("Salon", "Divan") == "Allumé")
        self.assistant.dire.side_effect = lambda q, langue=None: time.sleep(0.3) or "OK"
        debut = time.time()
        self.f._commander(lampes, True)
        self.assertTrue(all(self.f._resume(a)[0] for a in lampes))
        self.attendre(lambda: self.f.message.cget("text") == "C'est fait.")
        self.assertLess(time.time() - debut, 1)

    def test_clics_rapides(self):
        """Allumer puis éteindre aussitôt : les commandes partent dans l'ordre, la dernière l'emporte."""
        divan = self.appareil("Divan")
        self.attendre(lambda: self.etat("Salon", "Divan") == "Allumé")
        self.assistant.dire.reset_mock()
        self.assistant.dire.side_effect = lambda q, langue=None: time.sleep(0.15) or "OK"
        for _ in range(3):
            self.f._basculer([divan])
        self.assertIs(self.f._resume(divan)[0], False)
        self.attendre(lambda: not self.f._voulus)
        self.assertIs(self.f._resume(divan)[0], False)
        self.assertEqual(self.dits()[-1], ("éteins Divan",))

    def test_etat_perime(self):
        """Un état demandé avant un clic mais reçu après ne l'écrase pas."""
        self.attendre(lambda: self.etat("Salon", "Divan") == "Allumé")
        lent = threading.Event()
        def repondre(q, langue=None):
            if q == ap.RESUMES[ap.LUMIERE]:
                lent.wait(5)
                return "3 lumières sont allumées."
            return "OK"
        self.assistant.dire.side_effect = repondre
        self.f._lire_etats("Lumière")
        self.f._basculer([self.appareil("Divan")])
        self.attendre(lambda: not self.f._voulus)
        lent.set()
        self.attendre(lambda: self.etat("Salon", "lit") == "Allumé")
        self.assertEqual(self.etat("Salon", "Divan"), "Éteint")

    def test_reponse_oubliee(self):
        """Une réponse vide isolée est redemandée au lieu d'annoncer un échec."""
        self.attendre(lambda: self.etat("Salon", "Divan") == "Allumé")
        reponses = iter(["", "D'accord, j'éteins Divan."])
        self.assistant.dire.side_effect = lambda q, langue=None: next(reponses)
        self.f._basculer([self.appareil("Divan")])
        self.attendre(lambda: self.f.message.cget("text") == "C'est fait.")
        self.assertEqual(self.etat("Salon", "Divan"), "Éteint")

    def test_google_se_tait(self):
        self.attendre(lambda: self.etat("Salon", "Divan") == "Allumé")
        self.reponses["éteins Divan"] = ""
        self.f._basculer([self.appareil("Divan")])
        self.attendre(lambda: "n'a pas pu éteindre" in self.f.message.cget("text"))
        self.assistant.dire.side_effect = lambda q, langue=None: ""
        self.f._basculer([self.appareil("Divan")])
        self.attendre(lambda: "trop de demandes" in self.f.message.cget("text"))
        self.assertEqual(self.etat("Salon", "Divan"), "Allumé")

    def test_piece(self):
        """Trop de lampes pour la fenêtre : une tuile par pièce, et un clic ouvre la pièce."""
        self.attendre(lambda: self.etat("Salon", "Divan") == "Allumé")
        self.f._place = 1, 2
        self.f._ouvrir(None)
        tuile, lampes = self.f._tuiles_pieces["Salon"]
        self.assertTrue(tuile.allume)
        tuile.basculer()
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
        self.assertEqual(self.dits().count(("set Divan to red", "en-US")), 2)  # répété une fois, puis retenu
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

    def test_interrupteurs(self):
        self.attendre(lambda: self.etat("Salon", "Divan") == "Allumé")
        tout, _ = self.f._tout
        self.assertTrue(tout.allume)
        tout.invoke()
        self.assertIs(tout.allume, False)
        self.attendre(lambda: self.f.message.cget("text") == "C'est fait.")
        self.assertEqual(self.dits().count((ap.phrase("toutes les lumières", "off"),)), 1)
        self.assertEqual(self.etat("Salon", "Divan"), "Éteint")
        self.f._ouvrir(self.appareil("Divan"))
        self.assertIs(self.f.i_appareil.allume, False)
        self.f.i_appareil.invoke()
        self.attendre(lambda: (ap.phrase("Divan", "on"),) in self.dits() and not self.f._voulus)
        self.assertIn("Allumé", self.f.l_appareil.cget("text"))
        self.reponses[ap.phrase("Divan", "off")] = "Désolé, Divan est indisponible."
        self.f.i_appareil.invoke()
        self.attendre(lambda: "n'a pas pu éteindre" in self.f.message.cget("text"))
        self.assertTrue(self.f.i_appareil.allume)  # refusé : l'interrupteur revient à l'état réel

    def test_glisser_deposer(self):
        self.f.deiconify()
        self.f.page.unbind("<Configure>")  # nombre de tuiles choisi par le test, pas par la taille de la fenêtre
        self.f._place = 1, 9
        self.f._organiser()
        self.f.update()
        tuiles = [w for w in self.f.page.winfo_children()[-1].winfo_children() if isinstance(w, Tuile)]
        self.assertEqual([w.nom for w in tuiles], ["Bureau", "Divan", "lit"])
        premiere, derniere = tuiles[0], tuiles[2]
        premiere._saisir(MagicMock(x=90, y=20))
        premiere.glisser(derniere.winfo_rootx() + 5, derniere.winfo_rooty() + 5)
        premiere._clic(MagicMock(x=90, y=20, x_root=0, y_root=0))
        noms = [a["nom"] for a in config.charger()["appareils"] if a["type"] == ap.LUMIERE]
        self.assertEqual(noms, ["Divan", "lit", "Bureau"])
        self.assertEqual(len(config.charger()["appareils"]), 7)
        premiere._clic(MagicMock(x=premiere.winfo_width() - 10, y=20))  # le crayon
        self.assertEqual(self.f._vue[0], "modifier")
        # D'une page à l'autre : la pièce Salon est déposée sur « Suivant », qui s'ouvre.
        self.f._place = 1, 1
        self.f._ouvrir(None)
        self.f.update()
        tuiles = [w for w in self.f.page.winfo_children()[-1].winfo_children() if isinstance(w, Tuile)]
        suivant = dict(self.boutons(self.f.page))["Suivant  ›"]
        tuiles[0]._saisir(MagicMock(x=90, y=20))
        tuiles[0]._clic(MagicMock(x=90, y=20, x_root=suivant.winfo_rootx() + 5, y_root=suivant.winfo_rooty() + 5))
        self.assertEqual(self.f._feuillet, 1)
        self.assertEqual([a["nom"] for a in self.f._appareils if a["type"] == ap.LUMIERE], ["Bureau", "Divan", "lit"])

    def test_renommer_et_deplacer(self):
        self.attendre(lambda: self.etat("Salon", "Divan") == "Allumé")
        divan = self.appareil("Divan")
        self.f._ouvrir(("modifier", divan, None))
        self.f.c_nom.delete(0, "end")
        dict(self.boutons(self.f.page))["Enregistrer"].invoke()
        self.assertIn("vides", self.f.message.cget("text"))
        self.f.c_nom.insert(0, " Canapé  bleu ")
        self.f.c_piece.set("Bureau")
        dict(self.boutons(self.f.page))["Enregistrer"].invoke()
        self.assertIn("2 changements", self.f.message.cget("text"))
        tuile = self.f._objets["Salon", "Divan"]  # même identité, donc même état
        self.assertEqual((tuile.nom, tuile.detail, tuile.allume), ("Canapé bleu", "Bureau", True))
        tuile.basculer()
        self.attendre(lambda: ("éteins Divan",) in self.dits() and not self.f._voulus)
        self.f._construire()  # relu depuis le fichier
        self.assertEqual(self.f._objets["Salon", "Divan"].nom, "Canapé bleu")
        self.f._ouvrir(("nom_piece", "Bureau", None))
        self.f.c_nom.delete(0, "end")
        self.f.c_nom.insert(0, "salon")
        dict(self.boutons(self.f.page))["Enregistrer"].invoke()
        self.assertIn("existe déjà", self.f.message.cget("text"))
        self.f.c_nom.delete(0, "end")
        self.f.c_nom.insert(0, "Atelier")
        dict(self.boutons(self.f.page))["Enregistrer"].invoke()
        self.assertEqual({a["piece"] for a in config.charger()["appareils"]}, {"Atelier", "Salon"})

        self.f._aller("Réglages")
        self.f._ouvrir(("ecarts",))
        self.reponses[ap.phrase("Canapé bleu", "etat")] = "Malheureusement, je ne connais pas"
        dict(self.boutons(self.f.page))["C'est fait"].invoke()
        self.attendre(lambda: "ne connaît pas encore : Canapé bleu" in self.f.message.cget("text"))
        self.reponses[ap.phrase("Canapé bleu", "etat")] = "Canapé bleu est éteint"
        dict(self.boutons(self.f.page))["C'est fait"].invoke()
        self.attendre(lambda: "d'accord" in self.f.message.cget("text"))
        self.assertEqual(ap.ecarts(config.charger()["appareils"]), [])
        self.assertIs(self.f._resume(self.appareil("Canapé bleu"))[0], False)  # l'état a suivi

    def test_verification_vocale(self):
        self.attendre(lambda: self.etat("Salon", "Divan") == "Allumé")
        self.reponses.update({"est-ce que Divan est allumé ?": "Divan est allumé", "est-ce que lit est allumé ?": "",
                              "est-ce que Sapin est allumé ?": "Excusez-moi, Sapin n'est pas disponible actuellement."})
        self.f._aller("Réglages")
        self.f._ouvrir(("vocale",))
        self.f._ferme.wait = lambda _: None
        self.f.b_vocal.invoke()
        self.attendre(lambda: self.f.message.cget("text") == "Vérification terminée.")
        avis = {a["nom"]: a["vocal"] for a in config.charger()["appareils"]}
        self.assertEqual((avis["Divan"], avis["lit"], avis["Sapin"], avis["Enceinte bureau"]), ("ok", "inconnu", "hors", "hors"))
        self.assertTrue(self.appareil("Sapin")["hors_ligne"])
        self.assertIn("allume Divan", self.f._conseil_vocal(self.appareil("Divan")))
        # Google se tait en cours de route : ce qui reste n'est pas marqué comme inconnu.
        for a in self.f._appareils:
            a.pop("vocal")
        self.assistant.dire.side_effect = lambda q, langue=None: ""
        self.f.b_vocal.invoke()
        self.attendre(lambda: "trop de demandes" in self.f.message.cget("text"))
        self.assertIsNone(self.appareil("Divan").get("vocal"))

    def test_zones_de_clic(self):
        """La flèche ouvre, l'interrupteur bascule, le nom ne fait rien."""
        faits = []
        self.f.deiconify()
        fin = time.time() + 0.4  # la page se replace une fois affichée
        while time.time() < fin:
            self.f.update()

        def clics(ouvrir, basculer):
            tuile = Tuile(self.f.page, self.f.t, "", "Essai", "", ouvrir, basculer)
            tuile.pack(fill="x")
            self.f.update()
            l, s = tuile.winfo_width(), tuile.s
            for x in (100 * s, l - 70 * s, l - 23 * s):
                faits.clear()
                tuile._clic(MagicMock(x=x, y=20))
                yield list(faits)
            tuile.destroy()

        ouvrir, basculer = (lambda: faits.append("ouvrir")), (lambda: faits.append("basculer"))
        self.assertEqual(list(clics(ouvrir, basculer)), [[], ["basculer"], ["ouvrir"]])
        self.assertEqual(list(clics(None, basculer)), [[], ["basculer"], []])
        self.assertEqual(list(clics(ouvrir, None)), [["ouvrir"]] * 3)

    def test_intensite_puis_retour(self):
        self.f._ouvrir(self.appareil("Divan"))
        curseur = self.f.c_luminosite
        curseur.set(30)
        curseur._bouge(30)
        self.f._ouvrir(None)
        attendu = ap.phrase("Divan", "luminosite", 30)
        self.attendre(lambda: any(c.args[0] == attendu for c in self.assistant.dire.call_args_list))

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

        def connecter(_):
            self.assistant.connecte.return_value, self.assistant.expire = True, False

        self.assistant.connecter.side_effect = connecter
        self.assistant.dire.reset_mock()
        self.f.b_google.invoke()
        self.attendre(lambda: not self.f.c_google.winfo_manager() and self.assistant.dire.called)

    def test_changer_de_compte(self):
        self.f._aller("Réglages")
        dict(self.boutons(self.f.page))["Changer de compte"].invoke()
        champ = next(e for e in self.enfants(self.f.page) if isinstance(e, ctk.CTkEntry))
        boutons = dict(self.boutons(self.f.page))
        champ.insert(0, "pas une adresse")
        boutons["Se connecter"].invoke()
        self.assistant.connecter.assert_not_called()
        self.assertIn("pas complète", self.f.message.cget("text"))
        champ.delete(0, "end")
        champ.insert(0, " autre@exemple.test ")
        self.assistant.connecter.side_effect = OverDomoError("Connexion annulée.")
        boutons["Se connecter"].invoke()
        boutons["Annuler"].invoke()
        self.attendre(lambda: self.f.message.cget("text") == "Connexion annulée.")
        self.assistant.annuler.assert_called_once()
        self.assistant.connecter.side_effect = lambda adresse: setattr(self.assistant.compte, "return_value", adresse)
        boutons["Se connecter"].invoke()
        self.attendre(lambda: "avec autre@exemple.test" in self.f.message.cget("text"))
        self.assertIn("Lumières et objets : autre@exemple.test", [e.cget("text") for e in self.enfants(self.f.page) if isinstance(e, ctk.CTkLabel)])

    def choisir_musique(self, *droits, adresse="premium@exemple.test", expire=False):
        """Un compte de la musique qui a accordé ces droits."""
        self.son.compte.return_value, self.son.expire = adresse, expire
        self.son.enregistre.return_value, self.son.connecte.return_value = True, not expire
        self.son.permet.side_effect = lambda voulus=None: set(voulus or [*SCOPES, *DROITS]) <= set(droits)

    def test_compte_de_la_musique(self):
        """Une seule adresse pour les enceintes et les playlists ; la maison garde la sienne."""
        def textes():
            return " ".join(e.cget("text") for e in self.enfants(self.f.page) if isinstance(e, ctk.CTkLabel))

        def bouton(nom):
            dict(self.boutons(self.f.page))[nom].invoke()

        def champ():
            return next((e for e in self.enfants(self.f.page) if isinstance(e, ctk.CTkEntry)), None)

        def dire(q, *_):
            return {"joue Kyo": "Voici Kyo", "quelle heure est-il ?": "20:24"}.get(q, "")

        self.assertEqual(self.f.demander("joue Kyo"), "D'accord")
        self.son.dire.assert_not_called()  # sans second compte, celui de la maison sert à tout
        self.f._aller("Réglages")
        self.assertIn("tes enceintes utilisent celui de la maison", textes())
        bouton("Choisir un compte")
        champ().insert(0, "premium@exemple.test")
        self.son.connecter.side_effect = lambda _: self.choisir_musique(*SCOPES, *DROITS)
        bouton("Se connecter")
        self.attendre(lambda: "Tes enceintes et tes playlists utilisent maintenant premium@exemple.test." in self.messages)
        self.assertIn("Enceintes et playlists : premium@exemple.test", textes())
        self.assistant.connecter.assert_not_called()

        self.assistant.dire.reset_mock()
        self.son.dire.side_effect = dire
        self.assertEqual(self.f.demander("joue Kyo"), "Voici Kyo")
        with self.assertRaisesRegex(OverDomoError, "ta maison avec premium@exemple.test"):
            self.f.demander("joue Orelsan")
        self.assistant.dire.assert_not_called()

        self.choisir_musique(*SCOPES, *DROITS, expire=True)
        self.attendre(lambda: "Reconnecte premium@exemple.test" in self.f.l_google.cget("text"))
        self.son.connecter.reset_mock()
        self.f.b_google.invoke()
        self.attendre(lambda: not self.f._a_connecter())
        self.son.connecter.assert_called_once_with("premium@exemple.test")
        self.assistant.connecter.assert_not_called()
        bouton("Changer ou retirer")
        self.assertIsNone(champ())
        self.son.retirer.side_effect = lambda: (self.choisir_musique(adresse=""), setattr(self.son.enregistre, "return_value", False))
        bouton("Retirer ce compte")
        self.assertEqual(champ().get(), "")
        self.assertIsNone(self.f._a_connecter())
        self.assertEqual(self.f.demander("joue Kyo"), "D'accord")

    def test_compte_des_playlists_a_autoriser(self):
        """Connecté avant la 2027.1.2 pour ses playlists seulement : un clic l'autorise aussi pour les enceintes."""
        self.choisir_musique(*DROITS)
        self.attendre(lambda: self.f.c_google.winfo_manager())
        self.assertIn("premium@exemple.test pour tes enceintes aussi", self.f.l_google.cget("text"))
        self.assertEqual(self.f.b_google.cget("text"), "Autoriser")
        self.assertTrue(self.collection.connecte())  # les playlists marchent déjà
        self.assertEqual(self.f.demander("joue Kyo"), "D'accord")
        self.son.dire.assert_not_called()
        self.assertIn("n'utilisent pas encore premium@exemple.test", self.f.station())
        self.f._aller("Réglages")
        dict(self.boutons(self.f.page))["Autoriser"].invoke()
        self.assertEqual(next(e for e in self.enfants(self.f.page) if isinstance(e, ctk.CTkEntry)).get(), "premium@exemple.test")
        self.son.connecter.side_effect = lambda _: self.choisir_musique(*SCOPES, *DROITS)
        self.f.b_google.invoke()
        self.attendre(lambda: not self.f.c_google.winfo_manager())
        self.son.connecter.assert_called_once_with("premium@exemple.test")
        self.son.dire.return_value = "Voici Kyo"
        self.assertEqual(self.f.demander("joue Kyo"), "Voici Kyo")
        self.assertIn("premium@exemple.test", self.f.station())
        self.choisir_musique(*SCOPES)
        self.assertFalse(self.collection.connecte())
        self.attendre(lambda: "pour tes playlists aussi" in self.f.l_google.cget("text"))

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
        l["recherche"].ecrire("fip")
        l["recherche"]._premier()
        self.attendre(lambda: self.enceintes.commander.called)
        self.enceintes.commander.assert_called_with("u1", "ecouter", {
            "nom": "FIP", "url": ecoute.RADIOS["FIP"], "type": "audio/mpeg"})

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
        cuisine = cuisine["recherche"]
        cuisine.choisir("Musique")
        cuisine._premier()  # rien d'écrit : rien à demander
        self.assistant.dire.assert_not_called()
        cuisine.ecrire(" Rick  Astley ")
        titre = {**annuaires._choix("titre", "Together (Live) [2006]", ident=1), "artiste": "Rick Astley", "artiste_id": 2}
        for service, agir, demande in (
                ("YouTube Music", cuisine._premier, "joue Rick Astley sur YouTube Music sur Cuisine"),
                ("Spotify", cuisine._premier, "joue Rick Astley sur Spotify sur Cuisine"),
                ("Spotify", lambda: cuisine._agir("lancer", titre), "joue Together de Rick Astley sur Spotify sur Cuisine")):
            self.f.choisir_service(service)
            for reponse, attendu in (("Je la lance sur Cuisine…", "Je la lance"), ("", "pas répondu")):
                self.reponses[demande] = reponse
                self.assistant.dire.reset_mock()
                agir()
                self.attendre(lambda: attendu in self.f.message.cget("text"))
                self.assertEqual(self.dits().count((demande,)), 1)  # jamais répétée : la musique repartirait
        self.assertEqual(config.charger()["service"], "Spotify")

    @staticmethod
    def cases(recherche, section=0):
        return {c["nom"]: c for c in recherche.grille._sections[section]["cases"]}

    def test_mon_pc(self):
        """Radios et podcasts se lancent par leur adresse, la musique par YouTube Music ; Google n'est jamais sollicité."""
        self.f._aller("Son")
        self.f._actualiser()
        self.assertEqual(list(self.f._lignes), ["u1", ordinateur.PC])  # « Toutes » ne compte que les enceintes
        self.assertIsNone(self.f._enceinte)
        self.assertTrue(self.f._lignes["u1"]["tuile"].choisie)  # une enceinte d'abord, tant que rien n'est choisi
        l = self.f._lignes[ordinateur.PC]
        l["tuile"].ouvrir()
        self.assertEqual(config.charger()["enceinte"], ordinateur.PC)
        self.attendre(lambda: self.assistant.dire.called)  # lecture des états à l'ouverture
        self.assistant.dire.reset_mock()
        pc = l["recherche"]
        pc.ecrire("fip")
        pc._premier()
        self.attendre(lambda: "Lecture : FIP" in self.messages)
        self.assertEqual(self.pc.commander.call_args.args[:2], (ordinateur.PC, "ecouter"))
        self.assertEqual(self.pc.commander.call_args.args[2]["url"], ecoute.RADIOS["FIP"])
        station = {"name": "Nostalgie Belgique", "url_resolved": "https://x.test/n", "codec": "MP3", "countrycode": "BE"}
        self.annuaire.return_value = [{**station, "name": "Nostalgie Vlaanderen"}, station]
        pc._agir("lancer", annuaires._radio("Nostalgie"))
        self.attendre(lambda: "Lecture : Nostalgie Belgique" in self.messages)
        self.annuaire.return_value = {}
        titre = {**annuaires._choix("titre", "Together (Live)", ident=1), "artiste": "Rick Astley", "artiste_id": 2}
        pc.choisir("Musique")
        pc.ecrire("L'été & moi")
        self.assertFalse(pc.services.winfo_manager())  # YouTube Music d'office
        self.pc.jouer_musique.return_value = "Trouvé"
        for agir, attendu in ((pc._premier, (("L'été & moi", ""), True)),
                              (lambda: pc._agir("lancer", titre), (("Together (Live)", "Rick Astley"), False)),
                              (lambda: pc._agir("lancer", annuaires._choix("artiste", "Kyo", ident=3)), (("", "Kyo"), True))):
            self.messages.clear()
            agir()
            self.attendre(lambda: "Lecture : Trouvé" in self.messages)
            appel = self.pc.jouer_musique.call_args
            self.assertEqual((appel.args, appel.kwargs["melange"]), attendu)
        autre = {**titre, "nom": "Autre"}
        self.pc.jouer_musique.side_effect = [youtube.Introuvable("absent"), "Autre"]
        self.playlist([titre, autre, titre])
        pc.ecrire("")
        pc.choisir("Musique")
        pc._agir("lancer", self.cases(pc)["Route"]["valeur"])  # un titre introuvable est passé
        self.attendre(lambda: self.pc.jouer_musique.call_args.args == ("Autre", "Rick Astley"))
        self.assertEqual(self.f._playlists[ordinateur.PC].rang, 1)
        self.pc.jouer_musique.side_effect = OverDomoError("YouTube a une question pour toi")
        self.f._avancer(ordinateur.PC, 1)
        self.attendre(lambda: "une question pour toi" in self.f.message.cget("text"))
        self.assertEqual(self.f._playlists, {})
        self.enceintes.commander.assert_not_called()
        self.assertFalse([a for a in self.assistant.dire.call_args_list if a.args[0].startswith("joue")])

    def test_sortie_du_pc(self):
        casque = ordinateur.decrire("c1", "Oreillette de casque (Corsair)")
        self.pc.sorties.return_value = [ordinateur.WINDOWS, casque]
        self.pc.choisir_sortie.side_effect = lambda s: setattr(self.pc, "sortie", s)
        self.pc.reglages.side_effect = lambda: {"sortie": self.pc.sortie, "volume": 30}
        self.f._aller("Son")
        self.f._actualiser()
        l = self.f._lignes[ordinateur.PC]
        self.assertEqual(l["sortie"].cget("text"), "Sortie : Choix de Windows")
        l["sortie"].invoke()
        self.attendre(lambda: "Corsair" in self.cases(l["recherche"]))
        l["recherche"]._agir("lancer", casque)
        self.attendre(lambda: "Le son du PC sort sur Corsair." in self.messages)
        self.assertIsNone(l["recherche"]._emission)
        self.f._actualiser()
        self.assertEqual(l["sortie"].cget("text"), "Sortie : Corsair")
        self.assertEqual(config.charger()["pc"], {"sortie": casque, "volume": 30})

    def test_podcast_par_enceinte(self):
        salon, cuisine = (l["recherche"] for l in self.deux_enceintes())
        double = [{"nom": "Titre", "jour": "26/12", "url": f"https://x.test/{i}.mp3", "type": "audio/mpeg"} for i in (1, 2)]
        cuisine.choisir("Podcast")
        cuisine.ecrire("legend")
        legend = self.cases(cuisine)["LEGEND"]["valeur"]
        with patch("overdomo.ecoute.episodes", side_effect=lambda _: time.sleep(0.1) or double):
            cuisine._agir("lancer", legend)  # un clic : le dernier épisode
            cuisine._agir("lancer", legend)  # double clic : une seule lecture
            self.attendre(lambda: "Lecture : Titre" in self.messages)
            self.enceintes.commander.assert_called_once_with("u2", "ecouter", double[0])
            cuisine._agir("ouvrir", legend)
            self.attendre(lambda: cuisine._emission and cuisine._emission[1])
        section = cuisine.grille._sections[0]
        self.assertEqual((section["titre"], len(section["cases"]), salon._emission), ("LEGEND", 2, None))
        cuisine._agir("lancer", section["cases"][1]["valeur"])
        self.attendre(lambda: self.enceintes.commander.call_args.args == ("u2", "ecouter", double[1]))
        cuisine._agir("retour", None)
        self.assertIn("LEGEND", self.cases(cuisine))
        with patch("overdomo.ecoute.episodes", side_effect=OverDomoError("Ce podcast ne répond pas")):
            cuisine._agir("ouvrir", legend)
            self.attendre(lambda: "ne répond pas" in self.f.message.cget("text"))
        self.assertIsNone(cuisine._emission)

    def test_recherche_en_direct(self):
        salon = self.deux_enceintes()[0]["recherche"]
        salon.choisir("Podcast")
        self.annuaire.reset_mock()
        self.annuaire.return_value = {"results": [
            {"collectionName": "Histoires de France", "collectionId": 7, "feedUrl": "https://x.test/7"},
            {"collectionName": "Le Cours de l'histoire", "collectionId": ecoute.PODCASTS["Le Cours de l'histoire"][1], "feedUrl": "https://x.test/8"}]}
        for texte in ("h", "hi", "his", "hist"):
            salon.ecrire(texte)
        locaux = ["Le Cours de l'histoire", "Un jour dans l'histoire (RTBF)"]
        self.assertEqual(list(self.cases(salon)), locaux)  # tout de suite, sans Internet
        self.attendre(lambda: isinstance(salon._annuaire, list))
        self.assertEqual([c["nom"] for c in salon.grille._sections[0]["cases"]], [*locaux, "Histoires de France"])
        self.assertEqual([c.args[0].split("/")[-1] for c in self.annuaire.call_args_list], ["search"])  # une demande, pas une par lettre
        self.annuaire.side_effect = OverDomoError("L'annuaire ne répond pas")
        salon.ecrire("zzzz")
        self.attendre(lambda: "ne répond pas" in salon.grille._sections[0]["aide"])
        salon.ecrire("")
        self.assertEqual([s["titre"] for s in salon.grille._sections], ["Mes podcasts", "Quelques podcasts"])

    def test_trois_categories(self):
        """Chaque catégorie a sa recherche, ses favoris et ses propositions."""
        salon = self.deux_enceintes()[0]["recherche"]
        artiste = annuaires._choix("artiste", "Téléphone", ident=1)
        with patch("overdomo.annuaires.propositions", side_effect=lambda cat, favoris: [
                {**annuaires._choix("artiste" if cat == "Musique" else cat.lower(), f"Pour {cat}", ident=99), "url": "http://x.test"}]):
            for choix in (connu("Rock"), connu("LEGEND"), artiste):
                salon._agir("etoile", choix)
            for cat, favori, titre in (("Radio", "Rock", "Mes radios"), ("Podcast", "LEGEND", "Mes podcasts"),
                                       ("Musique", "Téléphone", "Mes playlists, artistes et titres")):
                salon.choisir(cat)
                self.assertEqual((salon.grille._sections[0]["titre"], list(self.cases(salon))), (titre, [favori]))
                self.attendre(lambda: f"Pour {cat}" in self.cases(salon, 1))
                self.assertEqual(bool(salon.services.winfo_manager()), cat == "Musique")
        salon.choisir("Radio")
        salon.ecrire("legend")  # un podcast n'est pas une radio
        self.assertNotIn("LEGEND", self.cases(salon))
        salon.choisir("Podcast")  # ce qui est écrit est cherché dans la nouvelle catégorie
        self.assertIn("LEGEND", self.cases(salon))

    def playlist(self, titres, nom="Route"):
        f = self.collection.nouvelle()
        f |= {"nom": nom, "titres": titres}
        self.collection.garder(f)
        return f

    def page(self, genre=PagePlaylist):
        return next((e for e in self.f.page.winfo_children() if isinstance(e, genre)), None)

    def test_playlist(self):
        """Depuis l'onglet Son : un clic la lance, sa flèche l'ouvre, et les titres s'enchaînent."""
        l, _ = self.deux_enceintes()
        salon = l["recherche"]
        salon.choisir("Musique")
        self.assertEqual(self.cases(salon), {})
        titres = [{**annuaires._choix("titre", f"T{i}", ident=i), "artiste": f"A{i}", "artiste_id": i} for i in range(3)]
        fiche, etat, demandes = self.playlist(titres), self.enceintes.lister.return_value[0], []
        self.playlist([], "Vide")
        self.assistant.dire.side_effect = lambda q, langue=None: (demandes.append(q) if q.startswith("joue") else None) or "D'accord"

        def demande(i):
            return f"joue T{i} de A{i} sur YouTube Music sur Salon"

        self.f._aller("Son")
        self.assertEqual({n: c["detail"] for n, c in self.cases(salon).items()}, {"Route": "3 titres"})
        choix = self.cases(salon)["Route"]["valeur"]
        salon._agir("lancer", choix)
        self.attendre(lambda: demandes == [demande(0)])
        for i in (0, 1):  # chaque titre joue, puis se termine
            etat.update(titre=f"A{i} · T{i}", etat="PLAYING", position=1.0, duree=200.0)
            self.attendre(lambda: not self.f._playlists["u1"]._attente)
            self.attendre(lambda: l["playlist"].cget("text") == f"Route : {i + 1} / 3")
            etat["position"] = 198.0
            self.attendre(lambda: len(demandes) == i + 2)
        self.assertEqual(demandes, [demande(i) for i in range(3)])
        l["precedent"].invoke()  # dans la playlist, pas dans celle du service
        self.attendre(lambda: len(demandes) == 4)
        self.assertEqual(demandes[-1], demande(1))
        fiche["titres"] = [titres[2], titres[1]]  # modifiée pendant l'écoute : le titre en cours continue
        self.attendre(lambda: l["playlist"].cget("text") == "Route : 2 / 2")
        self.assertEqual(len(demandes), 4)
        self.enceintes.commander.assert_not_called()
        l["stop"].invoke()
        self.attendre(lambda: self.enceintes.commander.called)
        self.assertEqual(self.f._playlists, {})
        salon._agir("ouvrir", choix)
        self.assertEqual((self.f._onglet, self.page().fiche), ("Playlist", fiche))
        salon._agir("lancer", choix)
        self.assertIn("u1", self.f._playlists)
        salon.choisir("Radio")
        self.assertNotIn("Route", self.cases(salon))
        salon._agir("lancer", connu("FIP"))  # une autre écoute arrête la playlist
        self.assertEqual(self.f._playlists, {})

    def test_station_au_lieu_du_titre(self):
        """Sans Premium, Google le laisse entendre : on le dit clairement, pour un titre comme pour une playlist."""
        salon = self.deux_enceintes()[0]["recherche"]
        salon.choisir("Musique")
        titre = {**annuaires._choix("titre", "T", ident=1), "artiste": "A", "artiste_id": 1}
        self.reponses["joue T de A sur YouTube Music sur Salon"] = "OK, essayez cette station YouTube Music similaire à A"
        for lancer in (lambda: salon._agir("lancer", titre), lambda: self.f._enchainer("u1", [titre])):
            self.messages.clear()
            lancer()
            self.attendre(lambda: any("YouTube Music Premium ne semble pas actif sur moi@exemple.test" in m for m in self.messages))

    def test_silence_explique(self):
        """Google muet partout : trop de demandes. Muet seulement sur la maison : ce compte n'en fait pas partie."""
        salon = self.deux_enceintes()[0]["recherche"]
        salon.choisir("Musique")
        titre = {**annuaires._choix("titre", "T", ident=1), "artiste": "A", "artiste_id": 1}
        for heure, attendu in (("", "trop de demandes"), ("20:24", "pas accès à ta maison")):
            self.assistant.dire.side_effect = lambda q, langue=None: heure if "heure" in q else ""
            for lancer in (lambda: salon._agir("lancer", titre), lambda: self.f._enchainer("u1", [titre] * 3),
                           lambda: self.f._lire_etats("Lumière")):
                self.messages.clear()
                lancer()
                self.attendre(lambda: any(attendu in m for m in self.messages))
                self.attendre(lambda: not salon._occupe)
                self.assertEqual(self.f._playlists, {})

    def test_silence_econome(self):
        """Quand Google se tait partout, chaque appareil n'est demandé qu'une fois ; un oubli isolé est redemandé."""
        self.f._verifier_appareils = lambda: None  # pas d'autre lecture pendant le test
        self.f._aller("Réglages")
        a = self.appareil("Clim")
        question = ap.phrase(ap.nom_parle(a, self.f._pieces), "etat_clim")
        for reponses, attendu in (([], 1), (["", "La clim est allumée"], 2)):
            suite = iter(reponses)
            self.assistant.dire.reset_mock()
            self.messages.clear()
            self.assistant.dire.side_effect = lambda q, langue=None: (
                next(suite, "") if q == question else "Sapin est allumé" if reponses and q != question else "")
            self.f._lire_etats("Autres", self.f.b_google)
            self.attendre(lambda: self.f.b_google.cget("state") == "normal")
            self.assertEqual(self.dits().count((question,)), attendu)

    def test_limite_du_jour(self):
        class Limite(grpc.RpcError):
            def code(self):
                return grpc.StatusCode.RESOURCE_EXHAUSTED

        for details, attendu in (("limit 'ConverseRequestsPerDayPerProject'", "9 h"), ("PerMinute", "une minute"), (None, "une minute")):
            e = Limite()
            e.details = lambda: details
            self.assertIn(attendu, Assistant("fr-FR")._expliquer(e, grpc.StatusCode))

    def test_playlist_refusee(self):
        self.deux_enceintes()
        titres = [{**annuaires._choix("titre", f"T{i}", ident=i), "artiste": "A", "artiste_id": 1} for i in range(9)]
        demandes = []
        self.assistant.dire.side_effect = lambda q, langue=None: demandes.append(q) or "Désolé, je ne trouve pas"
        self.f._enchainer("u1", titres)
        self.attendre(lambda: any("Playlist arrêtée" in m for m in self.messages))
        self.assertEqual(sum(q.startswith("joue") for q in demandes), 3)

    def test_favoris_et_propositions(self):
        salon, cuisine = (l["recherche"] for l in self.deux_enceintes())
        for recherche in (salon, cuisine):
            recherche.choisir("Podcast")
        propose = {"type": "podcast", "nom": "Home", "url": "https://x.test/h", "id": 9, "styles": [["1488", "Criminologie"]]}
        crime = connu("L'Heure du crime")
        with patch("overdomo.annuaires.propositions", return_value=[propose]) as proposer:
            salon._agir("etoile", crime)
            self.attendre(lambda: "Home" in self.cases(cuisine, 1))  # favoris et propositions valent pour toutes
            proposer.assert_called_once_with("Podcast", [crime])
            self.assertEqual(cuisine.grille._sections[1]["titre"], "Pour toi : Criminologie")
            self.assertTrue(self.cases(cuisine)["L'Heure du crime"]["etoile"])
            self.assertEqual(config.charger()["favoris"], [crime])
            self.f._construire()  # relus au démarrage suivant
            self.f._actualiser()
            salon = self.f._lignes["u1"]["recherche"]
            salon.choisir("Podcast")
            self.attendre(lambda: "Home" in self.cases(salon, 1))
            salon._agir("etoile", self.cases(salon)["L'Heure du crime"]["valeur"])
        self.assertEqual(config.charger()["favoris"], [])
        self.assertEqual(salon.grille._sections[1]["titre"], "Quelques podcasts")

    def test_playlist_vers_une_autre_enceinte(self):
        salon, cuisine = self.deux_enceintes()
        titres = [{**annuaires._choix("titre", f"T{i}", ident=i), "artiste": f"A{i}", "artiste_id": i} for i in range(3)]
        self.assertFalse(salon["envoyer"].winfo_manager())
        self.f._enchainer("u1", titres, 1)
        self.f._actualiser()
        self.assertTrue(salon["envoyer"].winfo_manager())
        self.assertFalse(cuisine["envoyer"].winfo_manager())
        salon["envoyer"].invoke()
        self.assertEqual(list(self.cases(salon["recherche"])), ["Cuisine", "Mon PC"])
        self.enceintes.commander.side_effect = OverDomoError("débranchée")  # la playlist continue quand même ailleurs
        salon["recherche"]._agir("lancer", self.cases(salon["recherche"])["Cuisine"]["valeur"])
        self.attendre(lambda: call("joue T1 de A1 sur YouTube Music sur Cuisine") in self.assistant.dire.call_args_list)
        self.enceintes.commander.assert_called_once_with("u1", "stop", None)
        self.assertEqual((list(self.f._playlists), self.f._playlists["u2"].rang, self.f._enceinte), (["u2"], 1, "u2"))
        self.assertIsNone(salon["recherche"]._emission)

        self.pc.jouer_musique.return_value = "T1"
        self.enceintes.commander.side_effect = None
        self.f._envoyer_playlist("u2", ordinateur.PC)
        self.attendre(lambda: self.pc.jouer_musique.called)
        self.assertEqual(self.pc.jouer_musique.call_args.args, ("T1", "A1"))
        self.f._envoyer_playlist("u2", "u1")  # déjà partie
        self.assertIn("déjà arrêtée", self.f.message.cget("text"))
        self.assertEqual(list(self.f._playlists), [ordinateur.PC])

    def test_playlist_dans_tous_les_sens(self):
        self.deux_enceintes()
        titres = [{**annuaires._choix("titre", f"T{i}", ident=i), "artiste": "A", "artiste_id": 1} for i in range(9)]
        self.pc.jouer_musique.return_value = "T"
        self.f._enchainer("u1", titres, 4)
        ici = "u1"
        for vers in ("u2", ordinateur.PC, "u1", ordinateur.PC, "u2", "u1"):
            recherche_ici = self.f._lignes[ici]["recherche"]
            self.f._actualiser()
            self.f._lignes[ici]["envoyer"].invoke()
            lieu = next(c["valeur"] for c in self.cases(recherche_ici).values() if c["valeur"]["id"] == vers)
            recherche_ici._agir("lancer", lieu)
            self.attendre(lambda: list(self.f._playlists) == [vers])
            (self.pc if ici == ordinateur.PC else self.enceintes).commander.assert_called_with(ici, "stop", None)
            self.assertEqual((self.f._playlists[vers].titres, self.f._playlists[vers].rang), (titres, 4))
            ici = vers

    def test_creer_une_playlist(self):
        """Un nom, des chanteurs cochés, des artistes proches, puis l'écoute : rien ne part sur YouTube sans le demander."""
        self.deux_enceintes()
        kyo, zaz, hoshi, noe = (annuaires._choix("artiste", n, ident=i) for i, n in enumerate(("Kyo", "Zaz", "Hoshi", "Noé"), 1))
        self.f.favoris = [kyo]

        def composer(chanteurs, titres, ecartes, autres=False):
            return [t for c in chanteurs for t in des_titres((c["nom"] + " 1", c["nom"] + " 2"), c["nom"], c["id"])]

        def proches(chanteurs, titres):
            return [{**a, "raison": "Proche de " + chanteurs[0]["nom"]} for a in (zaz, hoshi)]

        patch.object(annuaires, "composer", side_effect=composer).start()
        patch.object(annuaires, "proches", side_effect=proches).start()
        patch.object(annuaires, "propositions", return_value=[zaz]).start()
        chercher = patch.object(annuaires, "chercher_annuaire", return_value=[noe, *des_titres(["Le Graal"], "Kyo", 1)]).start()
        self.f._aller("Playlist")
        liste = self.page(PageListes)
        self.assertIn("première playlist", liste.grille._sections[0]["aide"])
        dict(self.boutons(liste))["Nouvelle playlist"].invoke()
        page = self.page()
        self.assertEqual((page.onglet, self.collection.fiches), (CHANTEURS, []))
        self.attendre(lambda: list(self.cases(page)) == ["Kyo", "Zaz"])  # les favoris, et ce qui leur ressemble
        self.assertEqual(self.cases(page)["Kyo"]["detail"], "Dans tes favoris")
        page.nom.insert(0, "  Pour la <route>")
        page._nommer()
        page._agir("lancer", self.cases(page)["Kyo"]["valeur"])
        self.attendre(lambda: list(self.cases(page, 1)) == ["Zaz", "Hoshi"])
        self.attendre(lambda: self.messages[-1] == "Kyo est ajouté : 2 titres.")
        self.assertEqual((self.cases(page)["Kyo"]["coche"], self.cases(page)["Kyo"]["detail"]), (True, "2 titres"))
        page._agir("cocher", self.cases(page, 1)["Hoshi"]["valeur"])
        self.attendre(lambda: list(self.cases(page)) == ["Kyo", "Hoshi"] and list(self.cases(page, 1)) == ["Zaz"])
        self.attendre(lambda: page.l_resume.cget("text") == "4 titres · Kyo, Hoshi")
        page.champ.insert(0, "no")
        page._saisie()
        self.attendre(lambda: list(self.cases(page)) == ["Noé"])
        chercher.assert_called_once_with("Musique", "no")
        page._premier()
        self.attendre(lambda: list(self.cases(page)) == ["Kyo", "Hoshi", "Noé"])
        self.assertEqual(page.champ.get(), "")
        page._agir("lancer", self.cases(page)["Hoshi"]["valeur"])  # décoché : ses titres partent avec lui
        self.attendre(lambda: page.l_resume.cget("text") == "4 titres · Kyo, Noé")
        fiche, = self.collection.fiches
        self.assertEqual(fiche["nom"], "Pour la route")

        page.choisir(TITRES)
        self.assertEqual(list(self.cases(page)), ["Kyo 1", "Kyo 2", "Noé 1", "Noé 2"])
        page._agir("retirer", self.cases(page)["Noé 1"]["valeur"])
        page.champ.insert(0, "graal")
        page._saisie()
        self.attendre(lambda: list(self.cases(page)) == ["Le Graal"])
        page._premier()
        page._premier()
        self.assertEqual((self.messages[-1], self.cases(page)["Le Graal"]["icone"]), ("Ce titre est déjà dans la playlist.", dessin.COCHE))
        page._effacer()
        self.assertEqual(list(self.cases(page)), ["Kyo 1", "Kyo 2", "Noé 2", "Le Graal"])
        question = self.f._question = MagicMock(return_value=False)
        self.attendre(lambda: page.b_autres.cget("state") == "normal")
        page.b_autres.invoke()
        question.assert_called_once()
        self.assertEqual(len(self.cases(page)), 4)
        self.assertEqual((fiche["youtube"], fiche["envoi"]), (None, False))
        dict(self.boutons(page))["‹  Retour"].invoke()
        self.assertEqual({n: c["detail"] for n, c in self.cases(self.page(PageListes)).items()}, {"Pour la route": "4 titres · Kyo, Noé"})
        self.assertEqual(Collection(MagicMock(), MagicMock()).fiches, self.collection.fiches)

    def test_ecouter_partout(self):
        """Un interrupteur par enceinte et pour le PC, seuls ou ensemble, au même titre."""
        self.deux_enceintes()
        fiche = self.playlist(des_titres(("T0", "T1", "T2", "T3")))
        self.f._aller("Playlist")
        liste = self.page(PageListes)
        liste._agir("lancer", fiche["id"])
        page = self.page()
        self.assertEqual((page.onglet, list(page.inters)), (TITRES, ["u1", "u2", ordinateur.PC]))
        self.pc.jouer_musique.return_value = "T"
        page.inters["u2"].invoke()
        self.assertEqual((list(self.f._playlists), page.inters["u2"].allume, page.inters["u1"].allume), (["u2"], True, False))
        self.attendre(lambda: page.c_lecture.winfo_manager() and "1 / 4 : T0 de A" in page.l_lecture.cget("text"))
        self.assertFalse(page.l_plusieurs.winfo_manager())
        dict(self.boutons(page))["Suivant"].invoke()
        page.inters[ordinateur.PC].invoke()  # en plus de la cuisine
        self.attendre(lambda: page.l_plusieurs.winfo_manager())
        self.attendre(lambda: self.pc.jouer_musique.called)
        self.assertEqual(self.pc.jouer_musique.call_args.args, ("T1", "A"))
        dict(self.boutons(page))["Suivant"].invoke()
        self.assertEqual({i: p.rang for i, p in self.f._playlists.items()}, {"u2": 2, ordinateur.PC: 2})
        page._agir("lancer", fiche["titres"][3])
        self.assertEqual({i: p.rang for i, p in self.f._playlists.items()}, {"u2": 3, ordinateur.PC: 3})
        self.assertEqual([c["icone"] == dessin.HAUT_PARLEUR for c in self.cases(page).values()], [False] * 3 + [True])
        page.inters["u2"].invoke()
        self.attendre(lambda: self.enceintes.commander.called)
        self.assertEqual((self.enceintes.commander.call_args.args, list(self.f._playlists)), (("u2", "stop", None), [ordinateur.PC]))
        autre = self.playlist(des_titres(("Z0",)), "Calme")
        self.f._ouvrir(("playlist", autre["id"]))
        page = self.page()
        self.assertFalse(page.inters[ordinateur.PC].allume)  # c'est l'autre playlist qui y joue
        page.inters[ordinateur.PC].invoke()
        self.assertIs(self.f._playlists[ordinateur.PC].fiche, autre)
        self.f._ouvrir(("playlist", None))
        self.page().inters["u1"].invoke()
        self.assertIn("vide", self.messages[-1])
        self.assertNotIn("u1", self.f._playlists)

    def test_playlist_sur_youtube(self):
        compte, page_youtube, yt = self.collection.compte, self.collection.page, FauxYouTube(Route="abcd")
        fiche = self.playlist(des_titres("xyz"), "Été")
        suite = threading.Event()
        page_youtube.trouver.side_effect = lambda nom, _: (suite.wait(5), nom if nom != "y" else None)[1]
        question = self.f._question = MagicMock(return_value=False)
        with patch("overdomo.collection.requests.request", yt):
            self.f._aller("Playlist")
            self.f._ouvrir(("playlist", fiche["id"]))
            page = self.page()
            self.assertEqual(page.b_envoyer.cget("text"), "Connecter YouTube")
            page.b_envoyer.invoke()
            boutons = dict(self.boutons(self.f.page))
            self.assertLessEqual({"Se connecter", "Activer YouTube", "Ouvrir Audience"}, set(boutons))
            compte.connecter.side_effect = lambda _: self.choisir_musique(*SCOPES, *DROITS)
            boutons["Se connecter"].invoke()
            self.attendre(self.page)  # retour tout seul à la playlist
            page = self.page()
            self.assertEqual((page.fiche, page.b_envoyer.cget("text")), (fiche, "Envoyer"))
            self.assertEqual(page.l_etat.cget("text"), "Pas encore sur YouTube Music")
            self.assertEqual(yt.demandes, [])  # rien ne part tout seul
            page.b_envoyer.invoke()
            self.attendre(lambda: page.l_etat.cget("text") == "Envoi : 0 sur 3")
            self.assertEqual(page.b_envoyer.cget("text"), "Arrêter l'envoi")
            suite.set()
            self.attendre(lambda: "« Été » est à jour sur YouTube Music. 1 titre introuvable là-bas." in self.messages)
            self.attendre(lambda: page.l_etat.cget("text") == "À jour sur YouTube Music")
            self.assertEqual((yt.videos("Été"), page.b_envoyer.cget("state")), ("xz", "disabled"))
            self.assertIn("introuvable", self.cases(page)["y"]["detail"])

            page.nom.delete(0, "end")
            page.nom.insert(0, "Été indien")
            page._nommer()
            page.choisir(OPTIONS)
            page._partager("Publique")
            page._agir("retirer", fiche["titres"][0])
            self.attendre(lambda: page.l_etat.cget("text") == "À envoyer : 1 à retirer")
            page.b_envoyer.invoke()
            self.attendre(lambda: yt.videos("Été indien") == "z" and not fiche["envoi"])
            self.assertEqual(yt.listes["PL6"][1], "public")
            fiche["titres"] = [*fiche["titres"], *des_titres(f"{i:03}" for i in range(200))]
            self.attendre(lambda: page.l_etat.cget("text") == "À envoyer : 200 à ajouter, en 2 jours")
            fiche["titres"] = fiche["titres"][:2]
            with patch("webbrowser.open") as ouvrir:
                self.attendre(lambda: page.b_voir.cget("state") == "normal")
                page.b_voir.invoke()
            ouvrir.assert_called_once_with("https://music.youtube.com/playlist?list=PL6")

            dict(self.boutons(page))["‹  Retour"].invoke()
            liste = self.page(PageListes)
            self.attendre(lambda: list(self.cases(liste)) == ["Été indien", "Route"])  # celle du compte est là aussi
            self.assertEqual(self.cases(liste)["Route"]["detail"], "4 titres")
            liste._agir("lancer", self.cases(liste)["Route"]["valeur"])
            page = self.page()
            self.attendre(lambda: list(self.cases(page)) == [f"Titre {v}" for v in "abcd"])
            self.assertEqual(page.onglet, TITRES)
            self.pc.jouer_musique.return_value = "Titre a"
            page.inters[ordinateur.PC].invoke()
            self.attendre(lambda: self.pc.jouer_musique.called)
            self.assertEqual(self.pc.jouer_musique.call_args.kwargs["video"], "a")  # exactement celle de la playlist

            page.choisir(OPTIONS)
            self.attendre(lambda: page.b_supprimer.cget("state") == "normal")
            page.b_supprimer.invoke()  # refusé : rien ne part
            self.assertIn("« Route » (4 titres) d'OverDomo et de YouTube Music ?", question.call_args.args[1])
            self.assertEqual(yt.noms(), ["Route", "Été indien"])
            question.return_value = True
            page.b_supprimer.invoke()
            self.attendre(lambda: self.page(PageListes))
            self.assertEqual((yt.noms(), [f["nom"] for f in self.collection.fiches]), (["Été indien"], ["Été indien"]))

    def test_playlist_du_compte_jouee_sans_l_ouvrir(self):
        """Ses titres sont lus au moment où elle est lancée."""
        salon = self.deux_enceintes()[0]["recherche"]
        with patch("overdomo.collection.requests.request", FauxYouTube(Route="ab")):
            self.collection.lire_listes()
            salon.choisir("Musique")
            salon._agir("lancer", self.cases(salon)["Route"]["valeur"])
            self.attendre(lambda: ("joue Titre a de Kyo sur YouTube Music sur Salon",) in self.dits())

    def test_favori_retire_des_propositions(self):
        salon = self.deux_enceintes()[0]["recherche"]
        a, b = (annuaires._choix("artiste", n, ident=i) for i, n in enumerate("AB", 1))
        with patch("overdomo.annuaires.propositions", return_value=[a, b]):  # a y reste, comme avant une nouvelle recherche
            salon.choisir("Musique")
            self.attendre(lambda: len(salon.grille._sections[1]["cases"]) == 2)
            salon._agir("etoile", a)
            noms = [[c["nom"] for c in s["cases"]] for s in salon.grille._sections]
            self.assertEqual(noms, [["A"], ["B"]])

    def test_propositions_en_panne(self):
        """Sans Internet, on le dit ; on réessaie à la prochaine action, pas en boucle."""
        salon = self.deux_enceintes()[0]["recherche"]
        with patch("overdomo.annuaires.propositions", side_effect=OverDomoError("panne")) as proposer:
            salon.choisir("Musique")
            self.attendre(lambda: "ne répond pas" in salon.grille._sections[1]["aide"])
            fin = time.time() + 0.4
            while time.time() < fin:
                self.f.update()
                time.sleep(0.01)
            self.assertEqual(proposer.call_count, 1)
            salon.choisir("Musique")
            self.attendre(lambda: proposer.call_count == 2)

    def test_toutes_les_enceintes(self):
        self.deux_enceintes()
        toutes = self.f._lignes["toutes"]["recherche"]
        self.assertEqual(toutes.onglets.cget("values"), ["Radio", "Podcast"])
        toutes.ecrire("contact")
        self.assertEqual(self.cases(toutes), {})  # Google ne vise qu'une enceinte à la fois
        toutes.ecrire("jazz")
        toutes._premier()
        self.attendre(lambda: self.enceintes.commander.call_count == 2)
        self.assertEqual([c.args[0] for c in self.enceintes.commander.call_args_list], ["u1", "u2"])

    def test_grille(self):
        """Tout reste accessible par ‹ et ›, sans ascenseur, et chaque zone d'une case fait ce qu'elle montre."""
        faits = []
        cases = [{"icone": "x", "nom": f"Un nom vraiment très long pour une si petite case, numéro {i}", "detail": "d",
                  "etoile": False, "fleche": True, "valeur": i} for i in range(9)]
        grille = Choix(self.f, self.f.t, lambda *x: faits.append(x))
        grille.montrer([{"titre": "A", "cases": cases[:1]}, {"titre": "B", "cases": cases}])
        s = grille.s
        grille._taille = round(520 * s), round(150 * s)
        grille.peindre()
        vues = set()
        while True:
            zones = {z[4:]: z for z in grille._zones}
            vues |= {k for action, i, k in zones if action == "lancer" and i == 1}
            self.assertLessEqual(max(z[3] for z in grille._zones), grille._taille[1])
            if ("page", 1, 1) not in zones:
                break
            z = zones["page", 1, 1]
            grille._clic(MagicMock(x=z[0] + 3, y=z[1] + 3))
        self.assertEqual(vues, set(range(9)))
        z = zones["lancer", 0, 0]
        for x in (z[0] + 5, z[2] - 40 * s, z[2] - 5):
            grille._clic(MagicMock(x=x, y=z[1] + 5))
        self.assertEqual(faits, [("lancer", 0), ("etoile", 0), ("ouvrir", 0)])
        grille._survoler(("lancer", 0, 0))
        self.assertEqual(faits[-1], ("survol", cases[0]["nom"]))
        grille._survoler(None)
        self.assertEqual(faits[-1], ("survol", None))
        # Avec une case à cocher, le reste de la case garde son action.
        grille.montrer([{"titre": "C", "cases": [{"icone": "x", "nom": "N", "detail": "d", "coche": True, "valeur": 7}]}])
        for x in (5, 41 * s, 43 * s):
            grille._clic(MagicMock(x=x, y=grille._zones[0][1] + 5))
        self.assertEqual(faits[-3:], [("cocher", 7), ("cocher", 7), ("lancer", 7)])

    def test_radio_ecrite(self):
        cuisine = self.deux_enceintes()[1]["recherche"]
        self.attendre(lambda: self.assistant.dire.called)
        for ecrit, case, dit in (("  Sud  Radio ", "« Sud Radio »", "joue la radio Sud Radio sur Cuisine"),
                                 ("contact", "Radio Contact", "joue la Radio Contact sur Cuisine")):
            self.reponses[dit] = f"Je lance {case}"
            cuisine.ecrire(ecrit)
            cuisine._agir("lancer", self.cases(cuisine)[case]["valeur"])
            self.attendre(lambda: self.f.message.cget("text") == f"Je lance {case}")
            self.assistant.dire.assert_any_call(dit)  # des états peuvent être lus en même temps
        self.enceintes.commander.assert_not_called()

    def test_theme_change_pendant_le_chargement(self):
        cuisine = self.deux_enceintes()[1]["recherche"]
        legend = connu("LEGEND")
        with patch("overdomo.ecoute.episodes", side_effect=lambda _: time.sleep(0.3) or []):
            cuisine._ouvrir(legend)
            cuisine.ecrire("rock")
            cuisine._ouvrir(legend)
            self.f._construire()
            fin = time.time() + 0.8
            while time.time() < fin:
                self.f.update()
                time.sleep(0.01)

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
        self.f._objets["Salon", "Divan"].basculer()
        self.attendre(lambda: self.f.message.cget("text") == "panne" and not self.f._voulus)

    def test_tous_les_themes(self):
        self.assertEqual(len(THEMES), 12)
        for nom, theme in THEMES.items():
            self.f._changer_theme(nom)
            self.attendre(lambda: self.f.cget("fg_color") == theme.fond)
            self.assertIn(("Salon", "Divan"), self.f._objets)
        self.assertEqual(config.charger()["theme"], "Deadpool")

    def test_mise_a_jour_ferme_la_fenetre(self):
        self.maj.disponible = {"version": "9.0.0"}  # trouvée plus tard : bandeau seulement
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
