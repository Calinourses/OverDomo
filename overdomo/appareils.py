"""Appareils de la maison : import, phrases pour l'Assistant, lecture des états."""

import re
from html.parser import HTMLParser

from . import OverDomoError

LUMIERE, PRISE, CLIM, TELE, ENCEINTE, AUTRE = "lumiere", "prise", "clim", "tele", "enceinte", "autre"
ONGLETS = {"Son": (ENCEINTE,), "Lumière": (LUMIERE,), "Autres": (CLIM, TELE, PRISE, AUTRE)}

# Icônes de home.google.com
_ICONES = {"lightbulb": LUMIERE, "outlet": PRISE, "ac_unit": CLIM, "thermostat": CLIM, "tv": TELE,
           "speaker": ENCEINTE, "speaker_group": ENCEINTE, "nest_display": ENCEINTE}
COULEURS = {
    "Blanc chaud": "#ffd9a0", "Blanc froid": "#eaf4ff", "Rouge": "#e53935", "Orange": "#fb8c00",
    "Jaune": "#fdd835", "Vert": "#43a047", "Turquoise": "#26c6da", "Bleu": "#1e62e0",
    "Violet": "#8e44ec", "Rose": "#f06fa8"}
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


def nom_parle(appareil: dict, pieces: set[str]) -> str:
    """Nom à dire à Google, sans confusion possible avec une pièce."""
    nom = appareil["nom"]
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


def lire_lumieres(reponse: str, noms: list[str]) -> dict[str, bool]:
    """États déduits du résumé de Google, comme « A et B sont allumés. Et 22 lumières sont éteintes »."""
    etats, compte_allume, compte_eteint = {}, False, False
    for partie in re.split(r"\.\s+|\.$", reponse.lower()):
        allume, eteint = "allumé" in partie, "étein" in partie
        if allume == eteint:
            continue
        if re.search(r"\d+ lumières?", partie):
            compte_allume, compte_eteint = compte_allume or allume, compte_eteint or eteint
        for nom in sorted(noms, key=len, reverse=True):
            motif = rf"(?<!\w){re.escape(nom.lower())}(?!\w)"
            if re.search(motif, partie):
                etats[nom] = allume
                partie = re.sub(motif, " ", partie)
    if compte_eteint and not compte_allume:
        etats = {nom: etats.get(nom, False) for nom in noms}
    return etats


# Google ne donne pas la liste des appareils, mais il les compte.
COMPTAGES = {
    "total": "est-ce que l'appareil est allumé ?",
    LUMIERE: "est-ce que la lumière est allumée ?",
    PRISE: "est-ce que la prise est allumée ?",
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
