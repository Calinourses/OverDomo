"""Radios et podcasts gratuits proposés pour les enceintes."""

from email.utils import parsedate_to_datetime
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
PODCASTS = {
    "Affaires sensibles": _FRANCE.format(13940),
    "After Foot": "https://feeds.simplecast.com/VVMraBM_",
    "Choses à savoir": _ACAST.format("66057de88268a800162cadf2"),
    "Hondelatte raconte": _AUDIOMEANS.format("7773697e-dd5d-4650-808b-158712520883"),
    "HugoDécrypte": _ACAST.format("95497e34-ecc2-596a-b910-bb3342918621"),
    "Journal de 7 h (France)": _FRANCE.format(10055),
    "Journal de 19 h (France)": _FRANCE.format(11736),
    "L'Heure du crime": _AUDIOMEANS.format("de5ba943-e720-4988-a518-40404f231ff3"),
    "La Science, CQFD": _FRANCE.format(14312),
    "La Story": _ACAST.format("07b210dd-7af5-5b41-b04d-e4eb2a19e708"),
    "La Terre au carré": _FRANCE.format(10212),
    "Le Cours de l'histoire": _FRANCE.format(10076),
    "Le Masque et la plume": _FRANCE.format(14007),
    "LEGEND": _ACAST.format("646cbb0bb160e00011df3980"),
    "Les Clés (RTBF)": _AUDIOMEANS.format("50a12f62-cf6f-45e5-ba82-43d7b79a40ef"),
    "Les Grosses Têtes": _AUDIOMEANS.format("d7c6111b-04c1-46bc-b74c-d941a90d37fb"),
    "Les Pieds sur terre": _FRANCE.format(10078),
    "Silence on joue !": _ACAST.format("5b7ac427c6a58e726f576cff"),
    "Transfert": _AUDIOMEANS.format("f02d124c-01fa-4ddc-a6fe-9363f52c58bc"),
    "Un jour dans l'histoire (RTBF)": _AUDIOMEANS.format("6fb5b06a-59ac-473f-a5a7-e4ed3b568346"),
}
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


def chercher_podcast(texte: str) -> tuple[str, str]:
    """Nom et flux de l'émission la plus proche, dans l'annuaire public d'Apple."""
    try:
        reponse = requests.get("https://itunes.apple.com/search", timeout=15, params={
            "media": "podcast", "country": "FR", "limit": 5, "term": " ".join(texte.split())})
        reponse.raise_for_status()
        resultats = reponse.json()["results"]
    except (requests.RequestException, ValueError, KeyError) as e:
        raise OverDomoError("La recherche de podcasts ne répond pas pour l'instant.") from e
    for r in resultats:
        if r.get("feedUrl", "").startswith(("http://", "https://")):
            return r["collectionName"], r["feedUrl"]
    raise OverDomoError(f"Aucun podcast trouvé pour « {texte} ».")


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
