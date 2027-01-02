"""Enchaîne des titres sur une enceinte : Google n'en lance qu'un à la fois, OverDomo demande donc le suivant à temps."""

import time

MARGE = 3  # secondes avant la fin d'un titre pour demander le suivant : Google en met environ deux
PATIENCE = 25  # secondes laissées à l'enceinte pour lancer un titre demandé
FIN_PROCHE = 15  # un titre remplacé à moins de ceci de sa fin s'est terminé normalement
DEBUT = 15  # au début d'un titre, l'enceinte annonce parfois autre chose : enchaînement du service, publicité…
COURT = 45  # une annonce plus courte est une publicité, pas un titre
ESSAIS = 3  # titres de suite sans succès avant d'abandonner
SUIVANT, INTERROMPUE, ECHEC = "suivant", "interrompue", "échec"


class Playlist:
    """Suit la lecture d'une enceinte. suivre() dit quand passer au titre suivant, ou qu'autre chose a été lancé."""

    def __init__(self, titres, rang=0, marge=MARGE, fiche=None):
        self.titres, self.rang, self.marge, self.echecs = titres, rang, marge, 0
        self.fiche = fiche  # d'où viennent ces titres, voir collection.py
        self._attente, self._avant, self._piste = False, (None, 0), None
        self._debut = self._perdue = self._limite = 0
        self._reste = self._duree = None

    @property
    def titre(self):
        return self.titres[self.rang]

    def remplacer(self, titres):
        """La playlist a été modifiée pendant l'écoute : le titre en cours continue, et la suite change."""
        rang = next((n for n, t in enumerate(titres) if (t["nom"], t["artiste"]) == (self.titre["nom"], self.titre["artiste"])),
                    max(0, min(self.rang, len(titres)) - 1))
        self.titres, self.rang = titres, rang

    def demande(self, enceinte):
        """À appeler quand le titre courant est demandé à Google ; enceinte est l'état juste avant."""
        self._attente, self._limite = True, time.time() + PATIENCE
        self._avant = enceinte["titre"], enceinte["position"] or 0

    def rate(self):
        """Le titre n'a pas démarré : le suivant, ou l'abandon après plusieurs échecs."""
        self.echecs += 1
        return ECHEC if self.echecs >= ESSAIS else SUIVANT

    def suivre(self, enceinte):
        if enceinte.get("pub"):  # le titre reprendra, ou commencera, juste après
            return None
        maintenant, titre, position = time.time(), enceinte["titre"], enceinte["position"] or 0
        joue = enceinte["etat"] in ("PLAYING", "BUFFERING", "PAUSED")
        if self._attente:
            if joue and titre and (titre != self._avant[0] or position < self._avant[1]):
                self._attente, self.echecs = False, 0
                self._suivre_piste(titre, maintenant)
            elif maintenant > self._limite:
                return self.rate()
            return None
        fini = self._reste is None or self._reste <= FIN_PROCHE
        if not joue:
            self._perdue = self._perdue or maintenant
            if self._reste is not None and fini:
                return SUIVANT
            return INTERROMPUE if maintenant - self._perdue > 5 else None  # une coupure brève n'est pas un arrêt
        self._perdue = 0
        if titre and titre != self._piste:
            if maintenant - self._debut < DEBUT or self._duree and self._duree < COURT:
                self._suivre_piste(titre, maintenant)
                return None
            return SUIVANT if fini else INTERROMPUE
        self._duree = enceinte["duree"]
        self._reste = self._duree - position if self._duree else None
        if self._duree and self._duree >= COURT and self._reste <= self.marge and enceinte["etat"] != "PAUSED":
            return SUIVANT
        return None

    def _suivre_piste(self, titre, maintenant):
        self._piste, self._debut, self._perdue, self._reste, self._duree = titre, maintenant, 0, None, None
