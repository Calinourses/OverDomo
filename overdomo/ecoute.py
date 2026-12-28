"""Radios et podcasts gratuits proposés pour les enceintes, et phrases qui lancent une écoute par Google."""

import re
from email.utils import parsedate_to_datetime
from urllib.parse import quote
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
STATION = "Google joue une station au lieu du titre : {} Premium n'est pas actif sur le compte connecté."
SERVICES = ("Spotify", "YouTube Music")
_RECHERCHES = {"Spotify": "https://open.spotify.com/search/{}", "YouTube Music": "https://music.youtube.com/search?q={}"}
EPISODES = 20
_TAILLE_MAX = 5_000_000


def sans_details(titre: str) -> str:
    return " ".join(re.sub(r"[(\[].*?[)\]]", " ", titre).split()) or titre


def demande_musique(texte: str, service: str, enceinte: str, artiste: str = "") -> str:
    """Phrase pour l'Assistant, qui lance lui-même le service sur l'enceinte."""
    if artiste:  # « Un autre monde (Remasterisé) » se demande sans les parenthèses
        texte = f"{sans_details(texte)} de {artiste}"
    return f"joue {' '.join(texte.split())} sur {service} sur {enceinte}"


def page_musique(texte: str, service: str, artiste: str = "") -> str:
    """Page du service où choisir cette musique, pour l'écouter sur le PC."""
    return _RECHERCHES[service].format(quote(f"{sans_details(texte)} {artiste}".strip() if artiste else texte, safe=""))


def demande_radio(nom: str, enceinte: str) -> str:
    nom = " ".join(nom.split())
    if not nom.lower().startswith("radio "):
        nom = f"radio {nom}"
    return f"joue la {nom} sur {enceinte}"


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
