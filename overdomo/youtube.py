"""Musique sur ce PC : le site officiel de YouTube Music, joué dans une fenêtre placée hors de l'écran.

L'abonnement est celui du compte connecté dans cette fenêtre, sur la page de Google ; OverDomo ne voit pas le mot de
passe. La page vit dans le fil graphique : les autres fils y déposent leurs demandes, et attendent la réponse.
"""

import ctypes
import json
import threading
import time
import tkinter
from concurrent.futures import Future
from concurrent.futures import TimeoutError as Delai
from pathlib import Path
from urllib.parse import quote, urlsplit

from webview2.microsoft.web.webview2.core import (
    CoreWebView2ControllerWindowReference, CoreWebView2Environment, CoreWebView2EnvironmentOptions,
    CoreWebView2ScriptDialogKind)
from winrt.windows.foundation import Rect

from . import OverDomoError
from .annuaires import simplifier
from .ecoute import sans_details

SITE = "https://music.youtube.com/"
TAILLE = 1100, 760
PATIENCE = 20  # secondes laissées à une page, ou à un titre pour démarrer
# Sans clic dans la page, et même quand Windows la croit invisible.
_OPTIONS = "--autoplay-policy=no-user-gesture-required --disable-features=CalculateNativeWinOcclusion"

# Dans chaque page : annonce ce qui est joué, deux fois par seconde.
_SUIVI = """if (location.host === 'music.youtube.com') setInterval(() => {
  const v = document.querySelector('video'), m = navigator.mediaSession.metadata;
  chrome.webview.postMessage({
    pause: !v || v.paused, pret: !!v && v.readyState > 2, position: v && v.currentTime, duree: v && isFinite(v.duration) ? v.duration : null,
    titre: m && m.title, artiste: m && m.artist, pub: !!document.querySelector('.ad-showing'),
    connecte: !!(window.ytcfg && ytcfg.get('LOGGED_IN'))});
}, 500)"""
_PISTES = r"""(() => {
  const texte = e => e ? e.innerText.replace(/\s+/g, ' ').trim() : '';
  return [...document.querySelectorAll('ytmusic-responsive-list-item-renderer')].map(e => {
    const d = JSON.stringify(e.data || {}), id = d.match(/"videoId":"([\w-]+)"/);
    return id && {id: id[1], titre: texte(e.querySelector('.title')), detail: texte(e.querySelector('.secondary-flex-columns')),
                  officiel: d.includes('MUSIC_VIDEO_TYPE_ATV')};
  }).filter(Boolean)})()"""
_FILTRE_TITRES = """(() => {
  const p = [...document.querySelectorAll('ytmusic-chip-cloud-chip-renderer')]
    .find(p => JSON.stringify(p.data || {}).includes('"EgWKAQII'));
  if (p) (p.querySelector('a, button') || p).click();
  return !!p})()"""
_SORTIE = """navigator.mediaDevices.enumerateDevices().then(async l => {
  const mots = %s, s = mots.length && l.find(s => s.kind === 'audiooutput' && !['default', 'communications'].includes(s.deviceId)
                                   && mots.every(m => s.label.includes(m)));
  if (mots.length && !s) return false;
  await document.querySelector('video').setSinkId(s ? s.deviceId : '');
  return true}).catch(() => false)"""


class Introuvable(OverDomoError):
    """Ce titre n'est pas sur YouTube Music, ou n'a pas démarré : une playlist peut passer au suivant."""


def choisir(pistes: list[dict], titre: str, artiste: str, exact: bool) -> dict | None:
    """La piste demandée. Sans titre, la première de l'artiste ; sans exact, une version proche du titre convient."""
    titre, artiste, proches = simplifier(sans_details(titre)), simplifier(artiste), []
    for p in sorted(pistes, key=lambda p: (not p["officiel"], simplifier(p["titre"]) != titre)):  # avant « Titre (Live) »
        nom, tout = simplifier(sans_details(p["titre"])), f" {simplifier(p['titre'] + ' ' + p['detail'])} "
        if exact and not p["officiel"] or artiste and f" {artiste} " not in tout:
            continue
        if not titre or nom == titre or not artiste and all(f" {mot} " in tout for mot in titre.split()):
            return p
        if titre in nom or nom and nom in titre:
            proches.append((not p["officiel"], abs(len(simplifier(p["titre"])) - len(titre)), len(proches), p))
    return min(proches)[-1] if proches and not exact else None


class YouTube:
    def __init__(self, dossier: Path):
        self._dossier = dossier
        self._racine = self._executer = self._hote = self._env = self._controleur = self._page = None
        self._operations = {}  # gardées par le fil graphique, qui doit aussi les libérer
        self._verrou, self._chargee = threading.RLock(), threading.Event()
        self._demande, self._recu, self._adresse, self._trajet = None, {}, "", None
        self._voulu, self._reussie = "", False
        self.lancee = False  # vrai quand le son sort : avant, volume, sortie et silence attendent regler()

    def attacher(self, racine, executer) -> None:
        """executer(f) appelle f dans le fil graphique de la fenêtre racine."""
        self._racine, self._executer = racine, executer

    @property
    def active(self) -> bool:
        return self._demande is not None

    def etat(self) -> dict:
        r = self._recu
        etat = "BUFFERING" if not r.get("pret") else "PAUSED" if r["pause"] else "PLAYING"
        titre = "Publicité" if r.get("pub") else " · ".join(filter(None, (r.get("artiste"), r.get("titre"))))
        return {"etat": etat, "titre": titre or self._voulu, "position": r.get("position"), "duree": r.get("duree"),
                "suivant": True, "precedent": True, "deplacable": bool(r.get("duree")) and not r.get("pub"),
                "pub": bool(r.get("pub"))}

    # --- Écoute, hors du fil graphique ---

    def trouver(self, titre: str, artiste: str) -> str | None:
        """Identifiant de ce titre sur YouTube, sans le jouer ; aucun s'il est introuvable, ou après arreter()."""
        demande = self._demande = object()
        with self._verrou:
            piste = self._trouver(demande, titre, artiste)
        return piste["id"] if piste else None

    def rechercher(self, texte: str) -> list[dict]:
        """Ce que YouTube Music propose pour ce texte, sans rien jouer : d'abord ses meilleurs résultats, puis d'autres titres."""
        demande = self._demande = object()
        with self._verrou:
            self._ouvrir()
            self.couper(True)
            self._naviguer(f"{SITE}search?q={quote(texte, safe='')}")
            vues, filtre, limite = {}, False, time.time() + PATIENCE / 2
            while time.time() < limite and self._demande is demande:
                avant = len(vues)
                vues |= {p["id"]: p for p in self._js(_PISTES) or () if p["id"] not in vues}
                if vues and not filtre:  # la suite arrive dans la même page
                    filtre, limite = True, time.time() + 3
                    if not self._js(_FILTRE_TITRES):
                        break
                elif filtre and len(vues) > max(avant, 15):
                    break
                time.sleep(0.15)
        return list(vues.values())

    def _trouver(self, demande, titre, artiste):
        self._ouvrir()
        self._dans_tk(lambda: setattr(self._page, "is_muted", True))
        self._naviguer(f"{SITE}search?q={quote(f'{sans_details(titre)} {artiste}'.strip(), safe='')}")
        return self._chercher(demande, titre, artiste)

    def jouer(self, titre: str, artiste: str, melange: bool, regler) -> str:
        """Lance un titre, ou un mélange autour de lui. regler() pose la sortie et le volume, puis rend le son."""
        demande, self._voulu = object(), " · ".join(filter(None, (artiste, titre)))
        self._demande, self._recu, self.lancee = demande, {}, False
        try:
            with self._verrou:
                return self._jouer(demande, titre, artiste, melange, regler)
        except BaseException:
            if self._demande is demande:
                self.arreter()
            raise

    def _jouer(self, demande, titre, artiste, melange, regler):
        piste = self._trouver(demande, titre, artiste)
        if self._demande is not demande:
            return ""
        if not piste:
            raise Introuvable(f"YouTube Music n'a pas trouvé « {titre or artiste} ».")
        self._naviguer(f"{SITE}watch?v={piste['id']}" + f"&list=RDAMVM{piste['id']}" * melange)
        self._jusqu_a(demande, lambda: self._recu.get("pret"))
        if self._demande is not demande:
            return ""
        if not self._recu.get("pret"):
            raise Introuvable(f"YouTube Music n'a pas pu lancer « {piste['titre']} ».")
        if not self._recu.get("pub"):  # le début a joué en silence
            self.commander("position", 0)
        self.lancee = True
        regler()
        return piste["titre"]

    def _chercher(self, demande, titre, artiste):
        """D'abord dans les meilleurs résultats, puis parmi les seuls titres officiels ; à défaut, une vidéo de l'artiste."""
        vues, filtre, limite = {}, False, time.time() + PATIENCE / 2
        while time.time() < limite and self._demande is demande:
            vues |= {p["id"]: p for p in self._js(_PISTES) or ()}
            if piste := choisir(list(vues.values()), titre, artiste, exact=True):
                return piste
            if vues and not filtre and self._js(_FILTRE_TITRES):
                filtre, limite = True, time.time() + 4
            time.sleep(0.15)
        return choisir(list(vues.values()), titre, artiste, exact=False)

    def _jusqu_a(self, demande, condition):
        limite = time.time() + PATIENCE
        while time.time() < limite and self._demande is demande and not condition():
            time.sleep(0.05)

    def commander(self, action: str, valeur=None) -> None:
        lecteur = "document.getElementById('movie_player')"
        self._js({
            "lecture": f"{lecteur}.playVideo()", "pause": f"{lecteur}.pauseVideo()",
            "suivant": f"{lecteur}.nextVideo()", "precedent": f"{lecteur}.previousVideo()",
            "position": f"{lecteur}.seekTo({max(0.0, float(valeur or 0))}, true)",
            "volume": f"{lecteur}.setVolume({int(valeur or 0)})"}[action])

    def couper(self, muet: bool) -> None:
        self._dans_tk(lambda: setattr(self._page, "is_muted", muet))

    def sortir_sur(self, mots: list[str]) -> bool:
        """Envoie le son sur la sortie dont le nom contient ces mots ; sans mot, sur celle de Windows.

        Le navigateur ne nomme les sorties qu'aux pages autorisées à utiliser le micro : le droit est retiré aussitôt.
        """
        self._outil("Browser.grantPermissions", origin=SITE.rstrip("/"), permissions=["audioCapture"])
        try:
            reponse = self._outil("Runtime.evaluate", expression=_SORTIE % json.dumps(mots), awaitPromise=True, returnByValue=True)
        finally:
            self._outil("Browser.resetPermissions")
        return reponse.get("result", {}).get("value") is True

    def arreter(self) -> None:
        self._demande = None
        if self._page:
            self._executer(lambda: self._page and not self._visible() and self._page.navigate("about:blank"))

    def liberer(self) -> None:
        """Ferme la page, sauf si elle attend une réponse de l'utilisateur."""
        self._demande = None
        if self._page:
            self._executer(lambda: None if self._visible() else self.fermer())

    def connecter(self) -> None:
        """Montre la page, pour s'y connecter ou répondre à YouTube."""
        with self._verrou:
            self._ouvrir()
            if not self.active:
                self._naviguer(SITE, accord=False)
                self.couper(False)
        self._dans_tk(self._montrer)

    # --- Page ---

    def _naviguer(self, adresse, accord=True):
        def aller():
            self._chargee.clear()
            self._trajet = None  # une page abandonnée annonce aussi sa fin
            self._page.navigate(adresse)

        self._dans_tk(aller)
        if not self._chargee.wait(PATIENCE) or not self._reussie:
            raise OverDomoError("YouTube Music ne répond pas pour l'instant.")
        self._recu = {}  # ce qu'annonçait la page d'avant
        site = urlsplit(self._adresse).hostname  # aucun si l'écoute vient d'être arrêtée
        if accord and site and site != urlsplit(SITE).hostname:
            self._dans_tk(self._montrer)
            raise OverDomoError("YouTube a une question pour toi : réponds dans sa fenêtre, connecte ton compte Premium, "
                                "ferme-la, puis recommence.")

    def _js(self, code):
        return json.loads(self._attendre(lambda: self._page.execute_script_async(code)) or "null")

    def _outil(self, methode, **parametres):
        return json.loads(self._attendre(
            lambda: self._page.call_dev_tools_protocol_method_async(methode, json.dumps(parametres))) or "{}")

    def _dans_tk(self, faire):
        futur = Future()

        def executer():
            try:
                futur.set_result(faire())
            except Exception as e:
                futur.set_exception(e)

        self._executer(executer)
        return self._resultat(futur)

    def _attendre(self, creer):
        """Résultat d'une opération lancée par creer() dans le fil graphique."""
        futur = Future()

        def finie(operation, _etat):
            try:
                futur.set_result(operation.get_results())
            except Exception as e:
                futur.set_exception(e)
            self._operations.pop(futur, None)

        def lancer():
            try:
                operation = creer()
                self._operations[futur] = operation
                operation.completed = finie
            except Exception as e:
                futur.set_exception(e)

        self._executer(lancer)
        return self._resultat(futur)

    @staticmethod
    def _resultat(futur):
        try:
            return futur.result(PATIENCE)
        except (Delai, OSError, AttributeError) as e:  # AttributeError : page fermée entre-temps
            raise OverDomoError("YouTube Music ne répond pas pour l'instant.") from e

    def _ouvrir(self):
        if self._page:
            return
        try:
            self._dossier.mkdir(parents=True, exist_ok=True)
            fenetre = self._dans_tk(self._creer_hote)
            options = CoreWebView2EnvironmentOptions()
            options.additional_browser_arguments, options.language = _OPTIONS, "fr"
            self._env = self._attendre(
                lambda: CoreWebView2Environment.create_with_options_async("", str(self._dossier), options))
            self._controleur = self._attendre(lambda: self._env.create_core_webview2_controller_async(
                CoreWebView2ControllerWindowReference.create_from_window_handle(fenetre)))
            self._dans_tk(self._preparer)
            self._attendre(lambda: self._page.add_script_to_execute_on_document_created_async(_SUIVI))
        except (OverDomoError, OSError) as e:
            self._executer(self.fermer)
            raise OverDomoError("YouTube Music ne peut pas s'ouvrir. Vérifie que « Microsoft Edge WebView2 » est installé.") from e

    # --- Fil graphique ---

    def _creer_hote(self):
        self._hote = Hote(self._racine, self._cacher)
        self._hote.bind("<Configure>", lambda e: e.widget is self._hote and self._ajuster())
        return self._hote.winfo_id()

    def _preparer(self):
        page = self._page = self._controleur.core_webview2
        self._controleur.is_visible = True
        self._ajuster()
        page.settings.are_dev_tools_enabled = page.settings.is_status_bar_enabled = False
        page.settings.is_password_autosave_enabled = page.settings.is_general_autofill_enabled = False
        # « Quitter la page ? » bloquerait tout, hors de l'écran, à chaque changement de titre.
        page.settings.are_default_script_dialogs_enabled = False
        page.add_script_dialog_opening(
            lambda _, question: question.kind == CoreWebView2ScriptDialogKind.BEFOREUNLOAD and question.accept())
        page.add_navigation_starting(lambda _, trajet: setattr(self, "_trajet", trajet.navigation_id))
        page.add_navigation_completed(lambda _, trajet: trajet.navigation_id == self._trajet and self._arrivee(trajet.is_success))
        page.add_web_message_received(lambda _, message: self._noter(json.loads(message.web_message_as_json)))
        page.add_process_failed(lambda *_: self._executer(self.fermer))  # la prochaine écoute la rouvrira

    def _arrivee(self, reussie):
        self._adresse, self._reussie = self._page.source, reussie
        self._chargee.set()

    def _noter(self, recu):
        if self.active and isinstance(recu, dict):
            self._recu = recu

    def _ajuster(self):
        if self._controleur:
            self._controleur.bounds = Rect(0, 0, self._hote.winfo_width(), self._hote.winfo_height())

    def _visible(self):
        return bool(self._hote and self._hote.visible)

    def _montrer(self):
        self._hote.montrer()

    def _cacher(self):
        self._hote.cacher()
        if not self.active:
            self._page.navigate("about:blank")

    def fermer(self) -> None:
        self._demande = None
        controleur, hote = self._controleur, self._hote
        self._page = self._controleur = self._env = self._hote = None
        try:
            if controleur:
                controleur.close()
            if hote:
                hote.destroy()
        except (OSError, tkinter.TclError):
            pass  # la fenêtre principale est déjà fermée


class Hote(tkinter.Toplevel):
    """Fenêtre de la page : hors de l'écran pendant l'écoute, car le navigateur ne charge rien dans une page cachée."""

    def __init__(self, racine, fermee):
        super().__init__(racine, bg="#000000")
        self.title("YouTube Music")
        self.protocol("WM_DELETE_WINDOW", fermee)
        self.cacher()
        self.update_idletasks()

    def _placer(self, x, y, seule):
        self.withdraw()
        self.overrideredirect(seule)  # sans bord ni bouton dans la barre des tâches
        self.geometry(f"{TAILLE[0]}x{TAILLE[1]}+{x}+{y}")
        self.deiconify()
        self.visible = not seule

    def cacher(self):
        gauche, haut = (ctypes.windll.user32.GetSystemMetrics(i) for i in (76, 77))  # coin de tous les écrans réunis
        self._placer(gauche - TAILLE[0] - 100, haut - TAILLE[1] - 100, True)

    def montrer(self):
        self._placer(max(0, (self.winfo_screenwidth() - TAILLE[0]) // 2), max(0, (self.winfo_screenheight() - TAILLE[1]) // 2 - 30), False)
        self.lift()
        self.focus_force()
