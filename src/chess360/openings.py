"""Nombres locales de aperturas y deteccion de desviaciones."""

from __future__ import annotations

import re
from urllib.parse import urlparse


OPENING_NAMES = {
    "A00": "Apertura irregular", "A01": "Ataque Larsen", "A04": "Defensa Réti",
    "A07": "Ataque Barcza", "A10": "Defensa inglesa", "A20": "Apertura inglesa",
    "A40": "Apertura de peón dama", "A45": "Apertura de peón dama",
    "A46": "Defensa Torre", "A56": "Defensa Benoni",
    "B00": "Defensa King's Pawn", "B06": "Defensa moderna",
    "B07": "Defensa Pirc", "B10": "Defensa Caro-Kann",
    "B20": "Defensa siciliana", "B21": "Siciliana: ataque Grand Prix",
    "B22": "Siciliana Alapin", "B23": "Siciliana cerrada",
    "B50": "Siciliana moderna", "B70": "Siciliana Dragón",
    "C00": "Defensa francesa", "C20": "Apertura de peón rey",
    "C41": "Defensa Philidor", "C42": "Defensa Petrov",
    "C45": "Gambito escocés", "C50": "Gambito italiano",
    "C55": "Defensa de los dos caballos", "C60": "Apertura española",
    "D00": "Apertura de peón dama", "D02": "Sistema Londres",
    "D06": "Defensa del dama", "D20": "Gambito de dama aceptado",
    "D30": "Gambito de dama rehusado", "E00": "Apertura catalana",
    "E60": "Defensa india de rey",
}

KNOWN_LINES = {
    "C50": "e4 e5 Nf3 Nc6 Bc4",
    "C55": "e4 e5 Nf3 Nc6 Bc4 Nf6",
    "C60": "e4 e5 Nf3 Nc6 Bb5",
    "C41": "e4 e5 Nf3 d6",
    "C42": "e4 e5 Nf3 Nf6",
    "D02": "d4 d5 Nf3 Nf6",
    "D30": "d4 d5 c4 e6",
    "B20": "e4 c5",
    "B22": "e4 c5 c3",
    "B50": "e4 c5 Nf3 d6",
    "B70": "e4 c5 Nf3 d6 d4 cxd4 Nxd4 Nf6 Nc3 g6",
    "A04": "Nf3",
    "A07": "Nf3 d5 g3",
}


def name_from_eco(eco: str, eco_url: str = "") -> str:
    code = eco.strip().upper()
    if code in OPENING_NAMES:
        return OPENING_NAMES[code]
    if eco_url:
        slug = urlparse(eco_url).path.rstrip("/").split("/")[-1]
        move_sequence = re.search(
            r"(?:-{1,3}\d+(?:\.{1,3}|-)|\.{2,}\d+\.|-With-\d+-)",
            slug,
            flags=re.IGNORECASE,
        )
        if move_sequence:
            opening_slug = slug[:move_sequence.start()].rstrip("-_.")
            if opening_slug:
                slug = opening_slug

        words = re.sub(r"[-_]+", " ", slug)
        words = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", words)
        cleaned_words = " ".join(words.split())
        if cleaned_words:
            return " ".join(
                word[0].upper() + word[1:] for word in cleaned_words.split()
            )
    return "Apertura sin nombre"


def repertoire_deviation(eco: str, moves: list[str]) -> dict:
    known = KNOWN_LINES.get(eco.upper())
    if not known:
        return {
            "ultima_jugada_teorica": None,
            "ply_teorico": None,
            "desviacion": None,
            "linea_conocida": False,
        }
    known_moves = known.split()
    matched = 0
    for expected, actual in zip(known_moves, moves):
        if expected != actual:
            break
        matched += 1
    return {
        "ultima_jugada_teorica": known_moves[matched - 1] if matched else None,
        "ply_teorico": matched if matched else None,
        "desviacion": moves[matched] if matched < len(moves) else None,
        "linea_conocida": matched > 0,
    }
