"""Thèmes de couleurs, identiques à ceux de Souris numérique."""

from typing import NamedTuple


class Theme(NamedTuple):
    fond: str
    panneau: str
    bordure: str
    texte: str
    pale: str
    titre: str
    action: str
    alerte: str
    actif: str

    def melange(self, couleur: str, part: float) -> str:
        """Mélange une couleur avec le fond (part de 0 à 1)."""
        paires = zip(bytes.fromhex(couleur[1:]), bytes.fromhex(self.fond[1:]))
        return "#" + "".join(f"{round(a * part + b * (1 - part)):02x}" for a, b in paires)

    @property
    def clair(self) -> bool:
        return sum(bytes.fromhex(self.fond[1:])) > 384


DEFAUT = "Iron Man"
THEMES = {
    "Classique": Theme("#1E1E22", "#2E2E34", "#46464E", "#EBEBF0", "#96969F", "#EBEBF0", "#6EAAFF", "#F0AA32", "#5ADC78"),
    "Windows classique": Theme("#F0F0F0", "#FFFFFF", "#ADADAD", "#1A1A1A", "#6D6D6D", "#003399", "#0078D7", "#CA5010", "#107C10"),
    "Dark": Theme("#202020", "#2B2B2B", "#454545", "#FFFFFF", "#9D9D9D", "#FFFFFF", "#4CC2FF", "#FFB900", "#6CCB5F"),
    "Iron Man": Theme("#140709", "#24100F", "#5C0B10", "#F3E9DA", "#9C8B82", "#E8B547", "#C81E25", "#E8B547", "#6FE6FF"),
    "Captain America": Theme("#0A1220", "#13203A", "#2A3F66", "#EEF2F8", "#8E9BB3", "#D8DEE9", "#3D7BD9", "#E8434F", "#D8DEE9"),
    "Spider-Man": Theme("#10090C", "#1D1016", "#4A1420", "#F2ECEE", "#9A8C92", "#E33A47", "#2F63DB", "#E33A47", "#C9D1DC"),
    "Hulk": Theme("#0B110B", "#142014", "#2C4A2A", "#EAF3E6", "#8EA08A", "#5BC23F", "#8E4EC6", "#B7F04A", "#5BC23F"),
    "Thor": Theme("#0C0F15", "#161B24", "#333D4E", "#EDF1F7", "#8F9AAD", "#AAB4C3", "#B5202A", "#E0B84A", "#7FC8FF"),
    "Black Panther": Theme("#0B0A10", "#16141F", "#3A3354", "#ECEAF4", "#928CA8", "#B98CFF", "#8F6BFF", "#F0C75E", "#8F6BFF"),
    "Doctor Strange": Theme("#0F0B14", "#1B1422", "#3D2A4A", "#F1ECF5", "#9A8FA6", "#FF8A2A", "#2D5FA8", "#FFB347", "#FF8A2A"),
    "Wolverine": Theme("#0B0F1A", "#141B2C", "#2B3A5E", "#F3F1E6", "#9A9886", "#F5C400", "#1F4FBF", "#F5C400", "#C9CED6"),
    "Deadpool": Theme("#0D0A0A", "#1A1212", "#4A1414", "#F2E9E9", "#998A8A", "#E53935", "#A5101A", "#E53935", "#D9D9D9"),
}
