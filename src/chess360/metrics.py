"""Metricas agregadas adicionales serializables a JSON."""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime
from typing import Iterable

import chess


def add_percentages(rows: dict[str, dict[str, int]]) -> dict[str, dict[str, float | int]]:
    result: dict[str, dict[str, float | int]] = {}
    for name, counts in rows.items():
        total = counts["partidas"]
        result[name] = {
            **counts,
            "victorias_pct": round(counts["victorias"] / total * 100, 2) if total else 0.0,
            "derrotas_pct": round(counts["derrotas"] / total * 100, 2) if total else 0.0,
            "tablas_pct": round(counts["tablas"] / total * 100, 2) if total else 0.0,
        }
    return result


def _material_counts(board: chess.Board) -> dict[str, int]:
    pieces = board.piece_map()
    return {
        "queens": sum(piece.piece_type == chess.QUEEN for piece in pieces.values()),
        "rooks": sum(piece.piece_type == chess.ROOK for piece in pieces.values()),
        "bishops": sum(piece.piece_type == chess.BISHOP for piece in pieces.values()),
        "knights": sum(piece.piece_type == chess.KNIGHT for piece in pieces.values()),
        "pawns": sum(piece.piece_type == chess.PAWN for piece in pieces.values()),
    }


def classify_endgame(board: chess.Board) -> str:
    counts = _material_counts(board)
    queens = counts["queens"]
    rooks = counts["rooks"]
    bishops = counts["bishops"]
    knights = counts["knights"]
    minors = bishops + knights
    pawns = counts["pawns"]
    if queens:
        return "dama"
    if rooks:
        if minors:
            return "torres+piezas_menores"
        return "torres+peones" if pawns else "torres"
    if pawns and minors:
        return "piezas_menores+peones"
    if pawns:
        return "peones"
    if minors:
        if bishops == 2 and knights == 0:
            return "alfiles"
        if bishops == 1 and knights == 1:
            return "alfil_vs_caballo"
        if bishops == 0:
            return "caballos"
        return "piezas_menores"
    return "sin_piezas"


def endgame_entry_from_board(board: chess.Board, ply: int) -> dict:
    counts = _material_counts(board)
    non_pawn_material = (
        counts["queens"] * 9
        + counts["rooks"] * 5
        + counts["bishops"] * 3
        + counts["knights"] * 3
    )
    if (
        counts["queens"] == 0
        and non_pawn_material <= 16
        and counts["pawns"] <= 10
    ):
        return {
            "detectado": True,
            "ply": ply,
            "fase": "final" if ply > 40 else "medio_juego",
            "categoria": classify_endgame(board),
            "fen": board.fen(),
        }
    return {
        "detectado": False,
        "ply": None,
        "fase": None,
        "categoria": "sin_final_detectado",
        "fen": None,
    }


def endgame_entry(game: chess.pgn.Game) -> dict:
    board = game.board()
    for ply, node in enumerate(game.mainline(), start=1):
        move = node.move
        if move is None:
            continue
        board.push(move)
        entry = endgame_entry_from_board(board, ply)
        if entry["detectado"]:
            return entry
    return {
        "detectado": False,
        "ply": None,
        "fase": None,
        "categoria": "sin_final_detectado",
        "fen": None,
    }


def game_quality(game: chess.pgn.Game) -> dict:
    try:
        plies = game.end().ply()
    except Exception:
        plies = 0
    termination = (game.headers.get("Termination") or "").lower()
    aborted = (
        "abort" in termination
        or "cancel" in termination
        or game.headers.get("Result") == "*"
    )
    valid = plies >= 2 and not aborted
    reason = None
    if plies < 2:
        reason = "partida_sin_desarrollo"
    elif aborted:
        reason = "partida_abortada"
    return {"valida": valid, "plies": plies, "motivo": reason}


def analyze_heuristic_patterns(game: chess.pgn.Game, is_white: bool) -> dict:
    board = game.board()
    player = chess.WHITE if is_white else chess.BLACK
    repeated_pieces: Counter[str] = Counter()
    queen_moves = 0
    castling_late = True
    castling_plies: list[int] = []
    phase_times = {"apertura": [], "medio": [], "final": []}
    previous_clock: float | None = None
    piece_names = {
        chess.PAWN: "peon", chess.KNIGHT: "caballo", chess.BISHOP: "alfil",
        chess.ROOK: "torre", chess.QUEEN: "dama", chess.KING: "rey",
    }

    for ply, node in enumerate(game.mainline(), start=1):
        move = node.move
        if move is None:
            continue
        if board.turn == player:
            piece = board.piece_at(move.from_square)
            if piece is not None:
                name = piece_names[piece.piece_type]
                repeated_pieces[f"{name}:{chess.square_name(move.from_square)}"] += 1
                if piece.piece_type == chess.QUEEN and ply <= 16:
                    queen_moves += 1
            try:
                clock = node.clock()
                if clock is not None:
                    clock = float(clock)
                    if previous_clock is not None:
                        consumed = max(0.0, previous_clock - clock)
                        phase = "apertura" if ply <= 20 else "medio" if ply <= 40 else "final"
                        phase_times[phase].append(consumed)
                    previous_clock = clock
            except (TypeError, ValueError):
                pass
            if board.is_castling(move):
                castling_late = ply > 20
                castling_plies.append(ply)
        board.push(move)

    repeated = [{"pieza_casilla": key, "movimientos": count}
                for key, count in repeated_pieces.items() if count >= 3]
    return {
        "movimientos_repetidos": repeated,
        "salidas_tempranas_dama": queen_moves,
        "enroque": {
            "ausente": not castling_plies,
            "tardio": castling_late and bool(castling_plies),
            "ply": castling_plies[0] if castling_plies else None,
        },
        "tiempo_por_fase": {
            phase: {
                "promedio_seg": round(sum(values) / len(values), 2) if values else None,
                "movimientos": len(values),
            }
            for phase, values in phase_times.items()
        },
    }
