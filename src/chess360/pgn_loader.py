"""Lectura aislada de archivos PGN, con errores por partida."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import chess.pgn


def iter_games(pgn_path: str | Path) -> Iterator[tuple[chess.pgn.Game | None, str | None]]:
    """Devuelve partidas validas o incidencias sin detener el lote."""
    path = Path(pgn_path)
    try:
        source = path.open("r", encoding="utf-8", errors="replace")
    except (FileNotFoundError, OSError) as exc:
        yield None, f"No se pudo abrir '{path}': {exc}"
        return

    game_number = 0
    with source:
        while True:
            try:
                game = chess.pgn.read_game(source)
            except Exception as exc:
                game_number += 1
                yield None, f"PGN partida {game_number}: {exc}"
                continue
            if game is None:
                break
            game_number += 1
            if game.errors:
                errors = "; ".join(str(error) for error in game.errors)
                yield game, f"PGN partida {game_number}: error de parseo: {errors}"
            else:
                yield game, None
