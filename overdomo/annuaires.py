"""Ce qu'on peut écouter : catalogue, recherche et propositions pour les radios, les podcasts et la musique.

Un choix est un dictionnaire : type (radio, google, podcast, artiste, titre ou libre), nom, url, id et styles
[[code, nom]…]. Les radios de type « google » et la musique sont lancées par Google, le reste par son adresse.
Annuaires publics, sans compte : Radio Browser, Apple Podcasts et Deezer.
"""

import random
import time
import unicodedata
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache

import requests

from . import OverDomoError
from .ecoute import PODCASTS, RADIOS, RADIOS_GOOGLE, sans_details

CATEGORIES = ("Radio", "Podcast", "Musique")
_CATEGORIES = {"radio": "Radio", "google": "Radio", "podcast": "Podcast"}  # le reste est de la musique
PROPOSITIONS = 24
TITRES = 200  # au plus, dans une playlist

# Styles de radios : mot demandé à l'annuaire, nom affiché, et ce qui le trahit dans les étiquettes d'une radio.
STYLES_RADIOS = {
    "rock": ("Rock", ("rock",)), "metal": ("Metal", ("metal",)), "pop": ("Pop", ("pop", "hits", "top 40", "tubes")),
    "60s": ("Années 60", ("60s",)), "70s": ("Années 70", ("70s",)), "80s": ("Années 80", ("80s",)),
    "90s": ("Années 90", ("90s",)), "chanson": ("Chanson", ("chanson", "variété", "variete")),
    "jazz": ("Jazz", ("jazz",)), "blues": ("Blues", ("blues",)), "classical": ("Classique", ("classical", "classique")),
    "electro": ("Électro", ("electro", "dance", "house", "techno")), "hip hop": ("Hip-hop", ("hip hop", "hip-hop", "rap")),
    "funk": ("Funk et soul", ("funk", "soul", "disco", "groove")), "reggae": ("Reggae", ("reggae",)),
    "world": ("Monde", ("world", "latin", "afro")), "news": ("Infos", ("news", "info", "talk", "débat")),
    "culture": ("Culture", ("culture",)), "eclectic": ("Éclectique", ("eclectic", "éclectique"))}
_RADIOS = {
    "France Inter": "news culture", "France Info": "news", "France Culture": "culture", "France Musique": "classical jazz",
    "FIP": "eclectic", "Mouv'": "hip hop", "La Première": "news culture", "Classic 21": "rock", "Musiq3": "classical",
    "Tipik": "pop", "Années 60": "60s", "Années 70": "70s", "Années 80": "80s", "Années 90": "90s", "Blues": "blues",
    "Classique": "classical", "Électro": "electro", "Groove": "funk", "Hip-hop": "hip hop", "Jazz": "jazz",
    "Metal": "metal", "Monde": "world", "Nouveautés": "eclectic", "Pop": "pop", "Reggae": "reggae", "Rock": "rock",
    "Antipode": "pop", "Bel RTL": "news", "Fun Radio Belgique": "electro", "LN Radio": "news", "Nostalgie": "chanson 80s",
    "NRJ Belgique": "pop", "Radio Contact": "pop", "Vivacité": "news chanson"}
_STYLES_PODCASTS = {
    "1303": "Humour", "1304": "Éducation", "1324": "Culture et société", "1487": "Histoire", "1488": "Criminologie",
    "1489": "Actualités", "1490": "Actualité économique", "1502": "Loisirs", "1509": "Jeux vidéo", "1526": "Actus du jour",
    "1529": "Actualités sportives", "1530": "Actualité : analyses", "1531": "Divertissement", "1533": "Sciences",
    "1537": "Nature", "1543": "Documentaire", "1545": "Sports", "1546": "Football"}
_VOISINS = {"FR": "France", "BE": "Belgique", "LU": "Luxembourg", "CH": "Suisse", "CA": "Canada", "MC": "Monaco"}
_PAYS = _VOISINS | {"US": "États-Unis", "GB": "Royaume-Uni", "DE": "Allemagne", "IT": "Italie", "ES": "Espagne",
                    "NL": "Pays-Bas", "PT": "Portugal", "AT": "Autriche", "PL": "Pologne", "RU": "Russie"}
_BRUIT = {"radio", "rtbf", "fip", "hq", "hd", "mp3", "aac", "live"}  # « RTBF Classic 21 » est « Classic 21 »


def _choix(genre: str, nom: str, url: str = "", ident: int = 0, styles=()) -> dict:
    return {"type": genre, "nom": " ".join(nom.split()), "url": url, "id": ident, "styles": [list(s) for s in styles]}


def _styles_radio(etiquettes: str) -> list[tuple[str, str]]:
    return [(code, nom) for code, (nom, motifs) in STYLES_RADIOS.items() if any(m in etiquettes.lower() for m in motifs)]


def _radio(nom: str, url: str = "") -> dict:
    codes, connus = _RADIOS[nom], []
    for code in STYLES_RADIOS:  # « hip hop » compte deux mots
        if code in codes:
            connus.append((codes.index(code), code))
    return _choix("radio" if url else "google", nom, url, styles=[(c, STYLES_RADIOS[c][0]) for _, c in sorted(connus)])


CATALOGUE = {
    "Radio": [*(_radio(nom, url) for nom, url in RADIOS.items()), *map(_radio, RADIOS_GOOGLE)],
    "Podcast": [_choix("podcast", nom, url, ident, [(s, _STYLES_PODCASTS[s]) for s in styles.split()])
                for nom, (url, ident, styles) in PODCASTS.items()],
    "Musique": []}


def categorie(choix: dict) -> str:
    return _CATEGORIES.get(choix["type"], "Musique")


def cle(choix: dict) -> tuple:
    """Identité d'un choix, la même dans le catalogue, l'annuaire et les favoris."""
    if categorie(choix) == "Radio":
        mots = simplifier(choix["nom"]).split()
        return "Radio", "".join(m for m in mots if m not in _BRUIT) or "".join(mots)
    if choix["type"] == "podcast":
        return "podcast", choix["id"]
    # Le même titre existe souvent dans plusieurs albums.
    return choix["type"], simplifier(choix["nom"]), simplifier(choix.get("artiste", ""))


def detail(choix: dict) -> str:
    if choix["type"] == "titre":
        return choix["artiste"]
    if categorie(choix) == "Musique":
        return choix.get("raison") or "Artiste"
    styles = [nom for _, nom in choix["styles"]]
    if choix["type"] == "podcast":
        return styles[0] if styles else "Podcast"
    return " · ".join(filter(None, (", ".join(styles[:2]) or "Radio", choix.get("pays"))))


def actualiser(favoris: list[dict]) -> list[dict]:
    """Favoris enregistrés, avec l'adresse et les styles actuels de ceux qui sont au catalogue."""
    connus = {cle(c): c for liste in CATALOGUE.values() for c in liste}
    return [connus.get(cle(f), f) for f in favoris]


# --- Recherche ---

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


@lru_cache(128)
def chercher_annuaire(cat: str, texte: str) -> list[dict]:
    """Résultats des annuaires publics."""
    if cat == "Radio":
        return _stations(name=texte, limit=100)[:PROPOSITIONS]
    if cat == "Podcast":
        return _podcasts(_apple("search", media="podcast", limit=25, term=texte))
    with ThreadPoolExecutor(2) as fils:
        artistes = fils.submit(_deezer, "search/artist", q=texte, limit=10)
        titres = fils.submit(_deezer, "search/track", q=texte, limit=18)
        # L'annuaire ajoute des artistes sans rapport avec le nom écrit.
        return uniques([*chercher(texte, _artistes(artistes.result())), *_titres(titres.result())])


def uniques(choix: list[dict]) -> list[dict]:
    """Sans doublon : le premier garde sa place."""
    vus = {}
    for c in choix:
        vus.setdefault(cle(c), c)
    return list(vus.values())


def _lire(adresse: str, **parametres):
    try:
        reponse = requests.get(adresse, timeout=10, params=parametres)
        reponse.raise_for_status()
        return reponse.json()
    except (requests.RequestException, ValueError) as e:
        raise OverDomoError("L'annuaire ne répond pas pour l'instant.") from e


def _stations(**criteres) -> list[dict]:
    """Radios lisibles par une enceinte, les plus écoutées d'abord, celles de la région en tête."""
    criteres |= {"order": "clickcount", "reverse": "true", "hidebroken": "true"}
    try:
        lues = _lire("https://all.api.radio-browser.info/json/stations/search", **criteres)
    except OverDomoError:  # chaque serveur contient tout l'annuaire
        lues = _lire("https://de1.api.radio-browser.info/json/stations/search", **criteres)
    trouvees = [
        {**_choix("radio", r["name"].lstrip("#-*_|. "), r["url_resolved"], styles=_styles_radio(r.get("tags", ""))),
         "pays": _PAYS.get(r.get("countrycode"), r.get("countrycode", "")),
         "format": "audio/mpeg" if r["codec"] == "MP3" else "audio/aac"}
        for r in lues if r.get("codec") in ("MP3", "AAC", "AAC+") and not r.get("hls") and simplifier(r.get("name", ""))
        and r.get("url_resolved", "").startswith(("http://", "https://"))]
    return uniques(sorted(trouvees, key=lambda c: c["pays"] not in _VOISINS.values()))


def radio_directe(nom: str) -> dict:
    """La même radio par son adresse, pour celles que Google lance sur une enceinte ; elles sont toutes belges."""
    court = nom.removesuffix(" Belgique")
    trouvees = _stations(name=court, countrycode="BE", limit=30)
    if not trouvees:
        raise OverDomoError(f"{nom} n'a pas d'adresse directe pour l'instant. Écoute-la sur une enceinte.")
    voulues = [cle(_choix("radio", n)) for n in (court, f"{court} Belgique")]
    return next((c for c in trouvees if cle(c) in voulues), trouvees[0])


def _apple(adresse: str, **parametres) -> dict:
    return _lire(f"https://itunes.apple.com/{adresse}", country="FR", **parametres)


def _podcasts(donnees: dict) -> list[dict]:
    return [_choix("podcast", r["collectionName"], r["feedUrl"], r["collectionId"],
                   [(s, nom) for s, nom in zip(r.get("genreIds", ()), r.get("genres", ())) if s != "26"])
            for r in donnees.get("results", ())
            if r.get("collectionName") and r.get("collectionId") and r.get("feedUrl", "").startswith(("http://", "https://"))]


def _deezer(adresse: str, **parametres) -> list[dict]:
    for _ in range(4):
        reponse = _lire(f"https://api.deezer.com/{adresse}", **parametres)
        if reponse.get("error", {}).get("code") != 4:  # 4 : plus de 50 demandes en 5 secondes
            return reponse.get("data", [])
        time.sleep(2)
    raise OverDomoError("L'annuaire reçoit trop de demandes. Réessaie dans quelques secondes.")


def _artistes(donnees: list[dict]) -> list[dict]:
    return [_choix("artiste", a["name"], ident=a["id"]) for a in donnees if a.get("name")]


def _titres(donnees: list[dict]) -> list[dict]:
    return [{**_choix("titre", t["title"], ident=t["id"]), "artiste": t["artist"]["name"], "artiste_id": t["artist"]["id"]}
            for t in donnees if t.get("title")]


# --- Propositions ---

def gouts(favoris: list[dict]) -> tuple[dict[str, float], dict[str, str]]:
    """Poids des principaux styles dans les favoris, et leurs noms. Le style principal d'un podcast compte triple."""
    poids, noms = Counter(), {}
    for f in favoris:
        parts = [3 if f["type"] == "podcast" and not i else 1 for i in range(len(f["styles"]))]
        for (style, nom), part in zip(f["styles"], parts):
            poids[style] += part / sum(parts)
            noms[style] = nom
    return dict(poids.most_common(4)), noms


def titre_propositions(cat: str, favoris: list[dict]) -> str:
    if cat == "Musique":
        artistes = list(dict.fromkeys(f.get("artiste", f["nom"]) for f in reversed(favoris)))
        return "Pour toi : proche de " + ", ".join(artistes[:3]) if artistes else "Les artistes du moment"
    poids, noms = gouts(favoris)
    if poids:
        return "Pour toi : " + ", ".join(noms[s] for s in list(poids)[:3])
    return "Toutes les radios" if cat == "Radio" else "Quelques podcasts"


def _repartir(files: dict, poids: dict, exclus: set, cle_, combien=0) -> list[tuple]:
    """(élément, file) : chaque file donne ses premiers éléments en proportion de son poids, sans doublon."""
    files, pris, retenus = {f: list(l) for f, l in files.items()}, Counter(), []
    while len(retenus) < (combien or PROPOSITIONS) and any(files.values()):
        file = max((f for f in files if files[f]), key=lambda f: poids[f] / (pris[f] + 1))
        element = files[file].pop(0)
        if cle_(element) not in exclus:
            exclus.add(cle_(element))
            pris[file] += 1
            retenus.append((element, file))
    return retenus


@lru_cache(32)
def _radios_du_style(style: str) -> list[dict]:
    """Celles d'OverDomo, puis les radios francophones les plus écoutées."""
    connues = [c for c in CATALOGUE["Radio"] if c["styles"][0][0] == style]
    return connues + _stations(tag=style, language="french", limit=40)


@lru_cache(32)
def _podcasts_du_style(style: str) -> list[int]:
    entrees = _apple_classement(style).get("feed", {}).get("entry", [])
    return [int(e["id"]["attributes"]["im:id"]) for e in (entrees if isinstance(entrees, list) else [entrees])]


def _apple_classement(style: str) -> dict:
    return _lire(f"https://itunes.apple.com/fr/rss/toppodcasts/limit=40/genre={style}/json")


@lru_cache(64)
def _artistes_proches(ident: int) -> list[dict]:
    return _artistes(_deezer(f"artist/{ident}/related", limit=20))


def propositions(cat: str, favoris: list[dict]) -> list[dict]:
    """Ce qui ressemble aux favoris de cette catégorie ; sans favoris, de quoi commencer."""
    if cat == "Musique":
        return _proposer_musique(favoris)
    poids, noms = gouts(favoris)
    if not poids:
        return CATALOGUE[cat]
    lire = _radios_du_style if cat == "Radio" else _podcasts_du_style
    with ThreadPoolExecutor(len(poids)) as fils:
        files = dict(zip(poids, fils.map(lire, poids)))
    if cat == "Radio":
        return [_pour(c, s, noms[s]) for c, s in _repartir(files, poids, set(map(cle, favoris)), cle)]
    retenus = _repartir(files, poids, {f["id"] for f in favoris}, int)
    if not retenus:
        return []
    trouves = {c["id"]: c for c in _podcasts(_apple("lookup", id=",".join(str(i) for i, _ in retenus)))}
    return [_pour(trouves[i], s, noms[s]) for i, s in retenus if i in trouves]


def _pour(choix: dict, style: str, nom: str) -> dict:
    """Le premier style affiché est celui qui a valu la proposition."""
    return {**choix, "styles": [[style, nom], *(s for s in choix["styles"] if s[0] != style)]}


def _proposer_musique(favoris: list[dict]) -> list[dict]:
    """Artistes proches de ceux des favoris les plus récents ; d'abord ceux qui sont proches de plusieurs."""
    aimes = {}
    for f in reversed(favoris):
        ident = f.get("artiste_id", f["id"])
        if len(aimes) < 8:
            aimes.setdefault(ident, f.get("artiste", f["nom"]))
    if not aimes:
        return _artistes(_deezer("chart/0/artists", limit=30))
    with ThreadPoolExecutor(len(aimes)) as fils:
        files = dict(zip(aimes, fils.map(_artistes_proches, aimes)))
    communs = Counter(cle(a) for liste in files.values() for a in liste)
    files = {i: sorted(liste, key=lambda a: -communs[cle(a)]) for i, liste in files.items()}
    exclus = {("artiste", simplifier(f.get("artiste", f["nom"])), "") for f in favoris}
    return [{**a, "raison": f"Proche de {aimes[i]}"} for a, i in _repartir(files, dict.fromkeys(aimes, 1), exclus, cle)]


# --- Playlists ---

@lru_cache(128)
def _titres_de(ident: int) -> list[dict]:
    """Titres au nom de cet artiste, les plus écoutés d'abord ; l'annuaire en donne 100 au plus."""
    return [t for t in _titres(_deezer(f"artist/{ident}/top", limit=100)) if t["artiste_id"] == ident]


@lru_cache(128)
def _identifiant(artiste: str) -> int:
    """Celui de l'artiste qui porte exactement ce nom ; 0 s'il est inconnu."""
    return next((a["id"] for a in _artistes(_deezer("search/artist", q=artiste, limit=5))
                 if simplifier(a["nom"]) == simplifier(artiste)), 0)


def titre_lu(nom: str, artiste: str, video: str) -> dict:
    """Un titre tel que YouTube le donne."""
    return {**_choix("titre", nom), "artiste": artiste, "artiste_id": 0, "video": video}


def chanson(titre: dict) -> tuple[str, str]:
    """Identité d'une chanson, la même pour toutes ses versions."""
    return simplifier(sans_details(titre["nom"])), simplifier(titre["artiste"])


def composer(chanteurs: list[dict], titres=(), ecartes=(), autres=False) -> list[dict]:
    """Jusqu'à TITRES titres de ces chanteurs, à parts égales.

    Ceux qui y sont déjà restent tant qu'il y a la place, et toujours s'ils ont été choisis un par un ou viennent d'un autre
    chanteur. autres=True préfère au contraire ceux qui n'y sont pas. ecartes : chansons à ne plus proposer.
    """
    idents = [c["id"] for c in chanteurs]
    fixes = [t for t in titres if t.get("choisi") or t["artiste_id"] not in idents]
    if not idents or len(fixes) >= TITRES:
        return list(titres)
    with ThreadPoolExecutor(8) as fils:
        files = dict(zip(idents, fils.map(_titres_de, idents)))
    for ident, file in files.items():
        presents = [t for t in titres if t["artiste_id"] == ident and not t.get("choisi")]
        la = set(map(chanson, presents))
        # Les plus écoutés ont le plus de chances d'être choisis, sans que la playlist soit toujours la même.
        hasard = [t for _, t in sorted(enumerate(file), key=lambda x: (x[0] + 10) * random.random()) if chanson(t) not in la]
        files[ident] = hasard + presents if autres else presents + hasard
    retenus = [t for t, _ in _repartir(files, dict.fromkeys(idents, 1), {*map(chanson, fixes), *map(tuple, ecartes)}, chanson,
                                       TITRES - len(fixes))]
    gardes = {id(t) for t in (*fixes, *retenus)}
    anciens = [t for t in titres if id(t) in gardes]
    connus = set(map(id, anciens))
    nouveaux = [t for t in retenus if id(t) not in connus]
    random.shuffle(nouveaux)
    # Les nouveaux se glissent entre les anciens, qui gardent leur ordre.
    places = [((n + 0.5) / len(liste), t) for liste in (anciens, _alterner(nouveaux)) for n, t in enumerate(liste)]
    return [t for _, t in sorted(places, key=lambda x: x[0])]


def proches(chanteurs: list[dict], titres=()) -> list[dict]:
    """Artistes qui ressemblent à une playlist : d'abord ceux qui sont proches de plusieurs de ses chanteurs."""
    artistes = {}  # nom simplifié : (identifiant, nom), les chanteurs d'abord, puis les plus fréquents
    for ident, nom in [(c["id"], c["nom"]) for c in chanteurs] + [
            a for a, _ in Counter((t["artiste_id"], t["artiste"]) for t in titres if t["artiste"]).most_common()]:
        artistes.setdefault(simplifier(nom), (ident, nom))
    presents, trouves, noms = set(artistes), {}, list(artistes.values())[:20]
    with ThreadPoolExecutor(8) as fils:
        listes = list(fils.map(lambda a: _artistes_proches(ident) if (ident := a[0] or _identifiant(a[1])) else [], noms))
    for (_, nom), liste in zip(noms, listes):
        for rang, a in enumerate(liste):
            if simplifier(a["nom"]) not in presents:
                _, par, rangs = trouves.setdefault(a["id"], (a, [], []))
                par.append(nom)
                rangs.append(rang)
    classes = sorted(trouves.values(), key=lambda x: (-len(x[1]), sum(x[2]) / len(x[2])))
    return [{**a, "raison": "Proche de " + ", ".join(par[:2])} for a, par, _ in classes[:PROPOSITIONS]]


def _alterner(titres: list[dict]) -> list[dict]:
    """Jamais deux fois de suite le même artiste, tant que c'est possible."""
    titres, playlist, dernier = list(titres), [], None
    while titres:
        frequent, n = Counter(t["artiste"] for t in titres).most_common(1)[0]
        presse = 2 * n > len(titres) and frequent != dernier  # en attendant plus, il finirait à la suite de lui-même
        suivant = next((t for t in titres if (t["artiste"] == frequent if presse else t["artiste"] != dernier)), titres[0])
        titres.remove(suivant)
        playlist.append(suivant)
        dernier = suivant["artiste"]
    return playlist
