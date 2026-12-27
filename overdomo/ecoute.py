"""Radios et podcasts gratuits proposés pour les enceintes : catalogue, recherche et suggestions."""

import unicodedata
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from email.utils import parsedate_to_datetime
from functools import lru_cache
from xml.etree.ElementTree import ParseError, XMLPullParser

import requests

from . import VERSION, OverDomoError

_RF = "https://icecast.radiofrance.fr/{}-midfi.mp3"
_RTBF = "https://radio.rtbf.be/{}/mp3-128/me"
RADIOS = {
    # Généralistes
    "France Inter": _RF.format("franceinter"),
    "France Info": _RF.format("franceinfo"),
    "France Culture": _RF.format("franceculture"),
    "France Musique": _RF.format("francemusique"),
    "FIP": _RF.format("fip"),
    "Mouv'": _RF.format("mouv"),
    "La Première": "https://radios.rtbf.be/laprem1ere-128.mp3",
    "Classic 21": "https://radios.rtbf.be/classic21-128.mp3",
    "Musiq3": "https://radios.rtbf.be/musiq3-128.mp3",
    "Tipik": _RTBF.format("tipik"),
    # Par style
    "Années 60": _RTBF.format("c21-60s"),
    "Années 70": _RTBF.format("c21-70s"),
    "Années 80": _RTBF.format("c21-80s"),
    "Années 90": _RTBF.format("c21-90s"),
    "Blues": _RTBF.format("c21-blues"),
    "Classique": _RF.format("francemusiqueeasyclassique"),
    "Électro": _RF.format("fipelectro"),
    "Groove": _RF.format("fipgroove"),
    "Hip-hop": _RF.format("fiphiphop"),
    "Jazz": _RF.format("fipjazz"),
    "Metal": _RF.format("fipmetal"),
    "Monde": _RF.format("fipworld"),
    "Nouveautés": _RF.format("fipnouveautes"),
    "Pop": _RF.format("fippop"),
    "Reggae": _RF.format("fipreggae"),
    "Rock": _RF.format("fiprock"),
}

# Lancées par Google, qui passe par Radioplayer ou TuneIn, comme toute autre radio écrite par l'utilisateur.
RADIOS_GOOGLE = ("Antipode", "Bel RTL", "Fun Radio Belgique", "LN Radio", "Nostalgie", "NRJ Belgique", "Radio Contact",
                 "Vivacité")

_FRANCE = "https://radiofrance-podcast.net/podcast09/rss_{}.xml"
_AUDIOMEANS = "https://feeds.audiomeans.fr/feed/{}.xml"
_ACAST = "https://feeds.acast.com/public/shows/{}"
# Flux, numéro dans l'annuaire d'Apple, styles (le principal d'abord).
PODCASTS = {
    "Affaires sensibles": (_FRANCE.format(13940), 912451024, "1543 1324"),
    "After Foot": ("https://feeds.simplecast.com/VVMraBM_", 140644703, "1546 1545 1489 1529"),
    "Choses à savoir": (_ACAST.format("66057de88268a800162cadf2"), 1048372492, "1304 1324"),
    "Hondelatte raconte": (_AUDIOMEANS.format("7773697e-dd5d-4650-808b-158712520883"), 1146402624, "1488 1489"),
    "HugoDécrypte": (_ACAST.format("95497e34-ecc2-596a-b910-bb3342918621"), 1552365367, "1489"),
    "Journal de 7 h (France)": (_FRANCE.format(10055), 137331381, "1526 1489"),
    "Journal de 19 h (France)": (_FRANCE.format(11736), 418877476, "1489"),
    "L'Heure du crime": (_AUDIOMEANS.format("de5ba943-e720-4988-a518-40404f231ff3"), 389542173, "1488"),
    "La Science, CQFD": (_FRANCE.format(14312), 1134937775, "1533"),
    "La Story": (_ACAST.format("07b210dd-7af5-5b41-b04d-e4eb2a19e708"), 1460685072, "1526 1489 1490"),
    "La Terre au carré": (_FRANCE.format(10212), 294060079, "1537 1533"),
    "Le Cours de l'histoire": (_FRANCE.format(10076), 390164336, "1487"),
    "Le Masque et la plume": (_FRANCE.format(14007), 115156841, "1531 1489"),
    "LEGEND": (_ACAST.format("646cbb0bb160e00011df3980"), 1691740320, "1489 1324"),
    "Les Clés (RTBF)": (_AUDIOMEANS.format("50a12f62-cf6f-45e5-ba82-43d7b79a40ef"), 1409553727, "1530 1489 1324"),
    "Les Grosses Têtes": (_AUDIOMEANS.format("d7c6111b-04c1-46bc-b74c-d941a90d37fb"), 369369012, "1531 1489 1303"),
    "Les Pieds sur terre": (_FRANCE.format(10078), 160879442, "1324"),
    "Silence on joue !": (_ACAST.format("5b7ac427c6a58e726f576cff"), 327230089, "1509 1502 1324"),
    "Transfert": (_AUDIOMEANS.format("f02d124c-01fa-4ddc-a6fe-9363f52c58bc"), 1567870398, "1324"),
    "Un jour dans l'histoire (RTBF)": (_AUDIOMEANS.format("6fb5b06a-59ac-473f-a5a7-e4ed3b568346"), 698140598, "1487"),
}
_STYLES = {
    "1303": "Humour", "1304": "Éducation", "1310": "Musique", "1324": "Culture et société", "1487": "Histoire",
    "1488": "Criminologie", "1489": "Actualités", "1490": "Actualité économique", "1502": "Loisirs",
    "1509": "Jeux vidéo", "1526": "Actus du jour", "1529": "Actualités sportives", "1530": "Actualité : analyses",
    "1531": "Divertissement", "1533": "Sciences", "1537": "Nature", "1543": "Documentaire", "1545": "Sports",
    "1546": "Football"}
_STYLES_RADIOS = {"France Inter": "", "La Première": "", "France Info": "1489", "France Culture": "1324"}
SERVICES = ("Spotify", "YouTube Music")
EPISODES = 20
_TAILLE_MAX = 5_000_000


def demande_musique(texte: str, service: str, enceinte: str) -> str:
    """Phrase pour l'Assistant, qui lance lui-même le service sur l'enceinte."""
    return f"joue {' '.join(texte.split())} sur {service} sur {enceinte}"


def demande_radio(nom: str, enceinte: str) -> str:
    nom = " ".join(nom.split())
    if not nom.lower().startswith("radio "):
        nom = f"radio {nom}"
    return f"joue la {nom} sur {enceinte}"


# --- Catalogue, recherche et suggestions ---
# Un choix est un dictionnaire : type (radio, google ou podcast), nom, url, id (annuaire) et styles [[numéro, nom]…].

def _choix(genre: str, nom: str, url: str = "", ident: int = 0, styles: str = "") -> dict:
    return {"type": genre, "nom": nom, "url": url, "id": ident, "styles": [[s, _STYLES[s]] for s in styles.split()]}


CATALOGUE = [
    *(_choix("radio", nom, url, styles=_STYLES_RADIOS.get(nom, "1310")) for nom, url in RADIOS.items()),
    *(_choix("google", nom, styles="1310") for nom in RADIOS_GOOGLE),
    *(_choix("podcast", nom, *infos) for nom, infos in PODCASTS.items())]


def cle(choix: dict) -> tuple:
    """Identité d'un choix, la même dans le catalogue, l'annuaire et les favoris."""
    podcast = choix["type"] == "podcast"
    return podcast, podcast and choix["id"] or choix["nom"].lower()


def detail(choix: dict) -> str:
    if choix["type"] != "podcast":
        return "Radio"
    return f"Podcast · {choix['styles'][0][1]}" if choix["styles"] else "Podcast"


def simplifier(texte: str) -> str:
    """Sans accents, majuscules ni ponctuation : « L'Été » devient « l ete »."""
    texte = unicodedata.normalize("NFKD", texte.lower().replace("œ", "oe"))
    return " ".join("".join(c if c.isalnum() else " " for c in texte if not unicodedata.combining(c)).split())


def chercher(texte: str, choix: list[dict]) -> list[dict]:
    """Choix qui contiennent tous les mots écrits, dans leur nom ou leur style ; les noms les plus proches d'abord."""
    demande = simplifier(texte)
    trouves = []
    for c in choix:
        nom = simplifier(c["nom"])
        tout = f" {nom} {simplifier(detail(c))}"
        if demande and all(mot in tout for mot in demande.split()):
            rang = 0 if nom.startswith(demande) else 1 if f" {demande}" in f" {nom}" else 2 if demande in nom else 3
            trouves.append((rang, c))
    return [c for _, c in sorted(trouves, key=lambda x: x[0])]


def _annuaire(adresse: str, **parametres) -> dict:
    """Annuaire public de podcasts d'Apple, sans compte."""
    try:
        reponse = requests.get(f"https://itunes.apple.com/{adresse}", timeout=15, params=parametres)
        reponse.raise_for_status()
        return reponse.json()
    except (requests.RequestException, ValueError) as e:
        raise OverDomoError("L'annuaire des podcasts ne répond pas pour l'instant.") from e


def _podcasts(donnees: dict) -> list[dict]:
    return [{"type": "podcast", "nom": " ".join(r["collectionName"].split()), "url": r["feedUrl"], "id": r["collectionId"],
             "styles": [[s, nom] for s, nom in zip(r.get("genreIds", ()), r.get("genres", ())) if s != "26"]}
            for r in donnees.get("results", ())
            if r.get("collectionName") and r.get("collectionId") and r.get("feedUrl", "").startswith(("http://", "https://"))]


@lru_cache(64)
def chercher_annuaire(texte: str) -> list[dict]:
    return _podcasts(_annuaire("search", media="podcast", country="FR", limit=25, term=" ".join(texte.split())))


@lru_cache(32)
def _classement(style: str) -> list[int]:
    """Numéros des podcasts les plus suivis d'un style."""
    entrees = _annuaire(f"fr/rss/toppodcasts/limit=40/genre={style}/json").get("feed", {}).get("entry", [])
    return [int(e["id"]["attributes"]["im:id"]) for e in (entrees if isinstance(entrees, list) else [entrees])]


def gouts(favoris: list[dict]) -> tuple[dict[str, int], dict[str, str]]:
    """Poids de chaque style dans les favoris, et nom des styles. Le style principal d'un podcast compte triple."""
    poids, noms = Counter(), {}
    for f in favoris:
        for i, (style, nom) in enumerate(f["styles"]):
            poids[style] += 3 if f["type"] == "podcast" and not i else 1
            noms[style] = nom
    return dict(poids.most_common(4)), noms


def suggestions(favoris: list[dict], nombre: int = 24) -> list[dict]:
    """Podcasts les plus suivis dans les styles des favoris, chaque style selon son poids."""
    poids, noms = gouts(favoris)
    if not poids:
        return []
    with ThreadPoolExecutor(len(poids)) as fils:
        files = {style: list(liste) for style, liste in zip(poids, fils.map(_classement, poids))}
    vus, pris, retenus = {f["id"] for f in favoris}, Counter(), {}
    while len(retenus) < nombre and any(files.values()):
        style = max((s for s in files if files[s]), key=lambda s: poids[s] / (pris[s] + 1))
        ident = files[style].pop(0)
        if ident not in vus:
            vus.add(ident)
            pris[style] += 1
            retenus[ident] = style
    if not retenus:
        return []
    trouves = {c["id"]: c for c in _podcasts(_annuaire("lookup", country="FR", id=",".join(map(str, retenus))))}
    # Le style affiché est celui qui a valu la suggestion.
    return [{**trouves[i], "styles": [[s, noms[s]], *(x for x in trouves[i]["styles"] if x[0] != s)]}
            for i, s in retenus.items() if i in trouves]


def _episode(item) -> dict | None:
    fichier = item.find("enclosure")
    titre = " ".join((item.findtext("title") or "").split())
    if fichier is None or not titre or not fichier.get("type", "").startswith("audio/"):
        return None
    adresse = fichier.get("url", "").strip()
    if not adresse.startswith(("http://", "https://")):
        return None
    try:
        jour = parsedate_to_datetime(item.findtext("pubDate") or "").strftime("%d/%m")
    except ValueError:
        jour = ""
    genre = "audio/mpeg" if fichier.get("type") in ("audio/mpeg", "audio/mp3") else "audio/mp4"
    return {"nom": titre, "jour": jour, "url": adresse, "type": genre}


def episodes(adresse: str) -> list[dict]:
    """Derniers épisodes d'un podcast, sans télécharger tout le flux (parfois des milliers d'épisodes)."""
    lecteur, trouves, recu = XMLPullParser(["end"]), [], 0
    try:
        with requests.get(adresse, stream=True, timeout=15,
                          headers={"User-Agent": f"OverDomo/{VERSION}"}) as reponse:
            reponse.raise_for_status()
            for morceau in reponse.iter_content(32768):
                recu += len(morceau)
                lecteur.feed(morceau)
                for _, element in lecteur.read_events():
                    if element.tag == "item":
                        if e := _episode(element):
                            trouves.append(e)
                        element.clear()
                if len(trouves) >= EPISODES or recu > _TAILLE_MAX:
                    break
    except (requests.RequestException, ParseError) as e:
        raise OverDomoError("Ce podcast ne répond pas pour l'instant.") from e
    if not trouves:
        raise OverDomoError("Aucun épisode à écouter dans ce podcast.")
    return trouves[:EPISODES]
