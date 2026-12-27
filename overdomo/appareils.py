"""Appareils de la maison : import, phrases pour l'Assistant, lecture des états."""

import colorsys
import math
import re
from html.parser import HTMLParser

from . import OverDomoError

LUMIERE, PRISE, CLIM, TELE, ENCEINTE, AUTRE = "lumiere", "prise", "clim", "tele", "enceinte", "autre"
ONGLETS = {"Son": (ENCEINTE,), "Lumière": (LUMIERE,), "Autres": (CLIM, TELE, PRISE, AUTRE)}

# Icônes de home.google.com
_ICONES = {"lightbulb": LUMIERE, "outlet": PRISE, "ac_unit": CLIM, "thermostat": CLIM, "tv": TELE,
           "speaker": ENCEINTE, "speaker_group": ENCEINTE, "nest_display": ENCEINTE}
# Google n'accepte ni code ni teinte chiffrée, seulement des noms ; il en connaît bien plus en anglais.
# Chacun de ceux-ci a été accepté lors d'un essai sur une vraie lampe.
TEINTES = {
    "red": ("rouge", "#ff0000"), "crimson": ("cramoisi", "#dc143c"), "tomato": ("tomate", "#ff6347"),
    "salmon": ("saumon", "#fa8072"), "orange red": ("rouge orangé", "#ff4500"), "coral": ("corail", "#ff7f50"),
    "peach puff": ("pêche", "#ffdab9"), "dark orange": ("orange foncé", "#ff8c00"), "orange": ("orange", "#ffa500"),
    "gold": ("or", "#ffd700"), "khaki": ("kaki clair", "#f0e68c"), "yellow": ("jaune", "#ffff00"),
    "green yellow": ("jaune-vert", "#adff2f"), "chartreuse": ("chartreuse", "#7fff00"), "lime": ("vert vif", "#00ff00"),
    "spring green": ("vert printemps", "#00ff7f"), "aquamarine": ("aigue-marine", "#7fffd4"),
    "turquoise": ("turquoise", "#40e0d0"), "cyan": ("cyan", "#00ffff"), "deep sky blue": ("bleu azur", "#00bfff"),
    "sky blue": ("bleu ciel", "#87ceeb"), "dodger blue": ("bleu vif", "#1e90ff"),
    "cornflower blue": ("bleuet", "#6495ed"), "royal blue": ("bleu roi", "#4169e1"), "blue": ("bleu", "#0000ff"),
    "lavender": ("lavande", "#e6e6fa"), "medium purple": ("mauve", "#9370db"), "blue violet": ("bleu-violet", "#8a2be2"),
    "dark violet": ("violet foncé", "#9400d3"), "magenta": ("magenta", "#ff00ff"), "violet": ("violet clair", "#ee82ee"),
    "plum": ("prune", "#dda0dd"), "orchid": ("orchidée", "#da70d6"), "deep pink": ("rose vif", "#ff1493"),
    "hot pink": ("rose soutenu", "#ff69b4"), "pink": ("rose pâle", "#ffc0cb")}
# Pour les lampes dont Google ne comprend pas le nom dans une phrase anglaise.
TEINTES_FR = {
    "rouge": "#ff0000", "orange": "#ffa500", "jaune": "#ffff00", "vert": "#00ff00", "turquoise": "#40e0d0",
    "bleu": "#0000ff", "violet": "#8a2be2", "rose": "#ff69b4"}
KELVINS = 2000, 6500  # du blanc chaud au blanc froid
MODES = {"Chauffage": "chauffage", "Froid": "refroidissement", "Auto": "automatique", "Ventilation": "ventilation"}


class _Page(HTMLParser):
    """Lit la page « Appareils » de home.google.com enregistrée en HTML."""

    def __init__(self):
        super().__init__()
        self.appareils, self.groupes = [], []
        self._piece, self._icone, self._champ = "", "", None
        self._texte = ""

    def handle_starttag(self, tag, attrs):
        classes = (dict(attrs).get("class") or "").split()
        if tag in ("h2", "mat-icon"):
            self._champ = tag
        elif tag == "p" and ("title" in classes or "subtitle" in classes):
            self._champ = "title" if "title" in classes else "subtitle"
        else:
            return
        self._texte = ""

    def handle_data(self, data):
        if self._champ:
            self._texte += data

    def handle_endtag(self, tag):
        champ = self._champ
        if not champ or tag != ("p" if "title" in champ else champ):
            return
        self._champ, texte = None, " ".join(self._texte.split())
        if champ == "h2":
            self._piece = texte
        elif champ == "mat-icon":
            if not texte.startswith("keyboard_arrow"):
                self._icone = texte
            elif texte == "keyboard_arrow_down" and self.groupes:
                self.groupes[-1][1] = False
        elif champ == "title" and texte:
            if self._icone.endswith("_group") and self._icone != "speaker_group":
                self.groupes.append([texte, True])
            elif self._piece:
                self.appareils.append({"nom": texte, "piece": self._piece,
                                       "type": _ICONES.get(self._icone, AUTRE), "hors_ligne": False})
        elif champ == "subtitle" and self.appareils and re.match(r"(?i)hors connexion|offline", texte):
            self.appareils[-1]["hors_ligne"] = True


def lire_page(html: str) -> list[dict]:
    page = _Page()
    page.feed(html)
    if not page.appareils:
        raise OverDomoError("Aucun appareil dans ce fichier. Enregistre la page « Appareils » de Google Home.")
    replies = [nom for nom, deplie in page.groupes if not deplie]
    if replies:
        raise OverDomoError("Déplie d'abord ces groupes avec leur flèche, puis réenregistre la page : " + ", ".join(replies))
    # Google garde les anciens exemplaires d'une lampe remplacée : même nom, hors connexion.
    uniques = {}
    for a in page.appareils:
        cle = (a["piece"], a["nom"].lower())
        if cle not in uniques or uniques[cle]["hors_ligne"]:
            uniques[cle] = a
    return list(uniques.values())


# --- Noms, pièces et ordre choisis dans OverDomo ---
# Google ne laisse pas un programme Windows renommer ou déplacer un appareil. OverDomo garde donc le nom et
# la pièce que Google connaît (« nom_google », « piece_google ») tant que le changement n'y est pas fait aussi.

def chez_google(appareil: dict, champ: str) -> str:
    return appareil.get(f"{champ}_google", appareil[champ])


def changer(appareil: dict, champ: str, valeur: str) -> None:
    google = chez_google(appareil, champ)
    appareil[champ] = valeur
    if valeur == google:
        appareil.pop(f"{champ}_google", None)
    else:
        appareil[f"{champ}_google"] = google


def adopter(appareil: dict) -> None:
    """Le changement est fait chez Google aussi."""
    appareil.pop("nom_google", None)
    appareil.pop("piece_google", None)


def ecarts(appareils: list[dict]) -> list[tuple[str, str, str]]:
    """Changements que Google ne connaît pas encore : (quoi, avant, après)."""
    pieces = {}
    for a in appareils:
        pieces.setdefault(chez_google(a, "piece"), set()).add(a["piece"])
    nouvelles = [next(iter(p)) for p in pieces.values() if len(p) == 1]
    renommees = {avant: p for avant, (p, *autres) in pieces.items()
                 if not autres and p not in pieces and nouvelles.count(p) == 1}
    liste = [("Pièce", avant, apres) for avant, apres in renommees.items()]
    for a in appareils:
        if "nom_google" in a:
            liste.append(("Nom", a["nom_google"], a["nom"]))
        if a.get("piece_google", None) not in (None, *renommees):
            liste.append((f"Pièce de {chez_google(a, 'nom')}", a["piece_google"], a["piece"]))
    return liste


def reprendre(anciens: list[dict], nouveaux: list[dict]) -> list[dict]:
    """Nouvelle liste de Google, avec l'ordre, les noms et les pièces déjà choisis ici."""
    connus = {}
    for i, a in enumerate(anciens):
        # Le changement a pu être reporté chez Google en partie seulement.
        for piece in (a["piece"], chez_google(a, "piece")):
            for nom in (a["nom"], chez_google(a, "nom")):
                connus[piece, nom] = i
    for i, a in enumerate(anciens):  # la correspondance exacte l'emporte
        connus[chez_google(a, "piece"), chez_google(a, "nom")] = i
    rang = {}
    for a in nouveaux:
        i = connus.get((a["piece"], a["nom"]))
        rang[id(a)] = len(anciens) if i is None else i
        if i is not None:
            changer(a, "nom", anciens[i]["nom"])
            changer(a, "piece", anciens[i]["piece"])
            if anciens[i].get("vocal") == "ok":
                a["vocal"] = "ok"
    return sorted(nouveaux, key=lambda a: rang[id(a)])


def ranger(appareils: list[dict], ordre: list[dict]) -> list[dict]:
    """Met les appareils de `ordre` dans cet ordre, sans déplacer les autres."""
    suite, concernes = iter(ordre), {id(a) for a in ordre}
    return [next(suite) if id(a) in concernes else a for a in appareils]


def reconnu(appareil: dict, reponse: str) -> str:
    """Ce que montre la réponse à « est-ce que … est allumé ? » : ok, hors (ne répond pas) ou inconnu."""
    if chez_google(appareil, "nom").lower() not in reponse.lower():
        return "inconnu"
    return "hors" if refus(reponse) else "ok"


def nom_parle(appareil: dict, pieces: set[str]) -> str:
    """Nom à dire à Google, sans confusion possible avec une pièce."""
    nom = chez_google(appareil, "nom")
    if appareil["type"] == LUMIERE and nom.lower() in {p.lower() for p in pieces}:
        return f"la lumière {nom}"
    return nom


def degres(valeur: float) -> str:
    return f"{valeur:g}".replace(".", ",")


def phrase(nom: str, action: str, valeur=None) -> str:
    modeles = {
        "on": "allume {n}", "off": "éteins {n}",
        "luminosite": "règle la luminosité de {n} à {v} %",
        "couleur": "change la couleur de {n} en {v}",
        "blanc": "mets {n} à {v} kelvins",
        "temperature": "règle {n} sur {v} degrés",
        "mode": "mets {n} en mode {v}",
        "volume+": "monte le volume de {n}", "volume-": "baisse le volume de {n}",
        "muet": "coupe le son de {n}", "son": "remets le son de {n}",
        "etat": "est-ce que {n} est allumé ?", "etat_clim": "quelle est la température de {n} ?"}
    if action not in modeles:
        raise OverDomoError(f"Action inconnue : {action}")
    if action == "temperature":
        valeur = degres(valeur)
    return modeles[action].format(n=nom, v=valeur)


def _sur_la_roue(teinte: float, force: float) -> tuple[float, float]:
    angle = math.radians(teinte * 360)
    return force * math.cos(angle), force * math.sin(angle)


def plus_proche(teinte: float, force: float, codes: dict[str, str]) -> str:
    """Nom de la couleur la plus proche sur la roue (teinte et force de 0 à 1)."""
    ici = _sur_la_roue(teinte, force)

    def ecart(nom):
        rvb = (int(codes[nom][i:i + 2], 16) / 255 for i in (1, 3, 5))
        return math.dist(ici, _sur_la_roue(*colorsys.rgb_to_hsv(*rvb)[:2]))

    return min(codes, key=ecart)


def teinte_anglaise(teinte: float, force: float) -> str:
    return plus_proche(teinte, force, {nom: code for nom, (_, code) in TEINTES.items()})


def phrase_anglaise(appareil: dict, pieces: set[str], couleur: str) -> str:
    nom = chez_google(appareil, "nom")
    if nom_parle(appareil, pieces) != nom:
        nom = f"the {nom} light"
    return f"set {nom} to {couleur}"


def refus(reponse: str) -> bool:
    return bool(re.search(
        r"(?i)trouve pas|n'arrive pas|injoignable|hors connexion|indisponible|pas disponible|pas (encore )?été configuré"
        r"|malheureusement|désolé|excusez|impossible|ne peu[tx]|pas compatible|pas en charge", reponse))


def lire_etat(reponse: str) -> dict:
    """État d'un appareil : allume (True, False, None si inconnu), consigne, mesure, joignable."""
    etat = {"allume": None, "consigne": None, "mesure": None, "joignable": not refus(reponse)}
    if not etat["joignable"]:
        return etat
    r = reponse.lower()
    if m := re.search(r"réglée? sur (\d+(?:,\d+)?)", r):
        etat["allume"], etat["consigne"] = True, float(m[1].replace(",", "."))
    if m := re.search(r"actuel\w* (?:est )?de (\d+(?:,\d+)?)", r):
        etat["mesure"] = float(m[1].replace(",", "."))
    if "étein" in r or "désactivé" in r:
        etat["allume"] = False
    elif "allumé" in r or "activé" in r:
        etat["allume"] = True
    return etat


def lire_resume(reponse: str, noms: list[str]) -> dict[str, bool]:
    """États déduits du résumé de Google, comme « A et B sont allumés. Et 22 lumières sont éteintes »."""
    etats, compte_allume, compte_eteint = {}, 0, 0  # nombre d'appareils comptés sans être nommés
    for partie in re.split(r"\.\s+|\.$", reponse.lower()):
        allume, eteint = "allumé" in partie, "étein" in partie
        if allume == eteint:
            continue
        if compte := re.search(r"(\d+) (?:lumières?|prises?)", partie):
            compte_allume += allume * int(compte[1])
            compte_eteint += eteint * int(compte[1])
        for nom in sorted(noms, key=len, reverse=True):
            motif = rf"(?<!\w){re.escape(nom.lower())}(?!\w)"
            if re.search(motif, partie):
                etats[nom] = allume
                partie = re.sub(motif, " ", partie)
    if compte_eteint and not compte_allume:
        etats = {nom: etats.get(nom, False) for nom in noms}
    elif compte_allume and compte_allume + len(etats) == len(noms):  # sinon, on ne sait pas lesquels
        etats = {nom: etats.get(nom, True) for nom in noms}
    return etats


# Google ne donne pas la liste des appareils, mais il les compte.
RESUMES = {LUMIERE: "est-ce que la lumière est allumée ?", PRISE: "est-ce que la prise est allumée ?"}
COMPTAGES = {
    "total": "est-ce que l'appareil est allumé ?",
    **RESUMES,
    CLIM: "est-ce que la climatisation est allumée ?"}
_GENRES = {LUMIERE: ("lampe", "lampes"), PRISE: ("prise", "prises"), CLIM: ("climatiseur", "climatiseurs")}


def compter(reponse: str) -> int | None:
    """Total des appareils d'une réponse, qu'ils soient comptés ou nommés, joignables ou non."""
    total = 0

    def nombre(m):
        nonlocal total
        total += int(m[1]) if m[1].isdigit() else 1
        return ""

    def noms(m):
        nonlocal total
        total += len(re.split(r", | et | ou ", m[1]))
        return ""

    etat = r"(?:sont|est|ne sont|n'est) (?:allumé|éteint|activé|désactivé|pas disponible)\w*(?: actuellement)?"
    reste = re.sub(rf"(?i)(?<!\w)(\d+|une?) [a-zà-ÿ]+(?: [a-zà-ÿ]+)? {etat}", nombre, reponse)
    reste = re.sub(r"(?i)je ne trouve pas (.+?) pour l'instant", noms, reste)
    for phrase_ in re.split(r"\.\s*", reste):
        re.sub(rf"(?i)^[\s,]*(?:et )?(?:excusez-moi, )?(.+?) {etat}", noms, phrase_)
    return total or None


def nouveautes(anciens: dict, actuels: dict) -> str:
    """Phrase décrivant les appareils apparus depuis le dernier comptage, vide s'il n'y en a pas."""
    ajout = actuels["total"] - anciens["total"]
    if ajout <= 0:
        return ""
    details = []
    for genre, mots in _GENRES.items():
        n = actuels.get(genre, 0) - anciens.get(genre, actuels.get(genre, 0))
        if n > 0:
            details.append(f"{n} {mots[n > 1]}")
    texte = "1 nouvel appareil détecté" if ajout == 1 else f"{ajout} nouveaux appareils détectés"
    return texte + (f" ({', '.join(details)})" if details else "") + "."
