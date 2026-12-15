"""Analisis opcional con Stockfish. No usa resultados simulados."""

from __future__ import annotations

import shutil
from pathlib import Path
import chess
import chess.engine


def _phase(ply: int) -> str:
    if ply <= 20:
        return "apertura"
    if ply <= 40:
        return "medio_juego"
    return "final"


def _loss_in_pawns(score_before: int, score_after: int) -> float | None:
    if abs(score_before) >= 800 or abs(score_after) >= 800:
        return None
    return max(0.0, (score_before - score_after) / 100.0)


def find_stockfish(explicit_path: str | None = None) -> str | None:
    if explicit_path:
        path = Path(explicit_path)
        return str(path) if path.is_file() else None
    candidates = [
        shutil.which("stockfish"),
        "/usr/games/stockfish",
    ]
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return candidate
    return None


def analyze_with_stockfish(
    game: chess.pgn.Game,
    is_white: bool,
    stockfish_path: str,
    depth: int = 12,
) -> dict:
    player = chess.WHITE if is_white else chess.BLACK
    with chess.engine.SimpleEngine.popen_uci(stockfish_path) as engine:
        board = game.board()
        evaluations: list[dict] = []
        losses: list[float] = []
        breakpoints: list[dict] = []
        previous_score: float | None = None

        for ply, node in enumerate(game.mainline(), start=1):
            move = node.move
            if move is None:
                continue
            if board.turn == player:
                fen_before = board.fen()
                before = engine.analyse(board, chess.engine.Limit(depth=depth))
                score_before = before["score"].pov(player).score(mate_score=10000)
                best_move = before["pv"][0] if before.get("pv") else None
                best_move_san = board.san(best_move) if best_move else None
                board.push(move)
                after = engine.analyse(board, chess.engine.Limit(depth=depth))
                score_after = after["score"].pov(player).score(mate_score=10000)
                loss = _loss_in_pawns(score_before, score_after)
                if loss is None:
                    continue
                losses.append(loss)
                evaluations.append({
                    "ply": ply,
                    "fase": _phase(ply),
                    "perdida_peones": round(loss, 2),
                    "evaluacion_peones": round(float(score_after) / 100.0, 2),
                    "fen": fen_before,
                    "mejor_jugada": (
                        {"uci": best_move.uci(), "san": best_move_san}
                        if best_move is not None
                        else None
                    ),
                })
                if previous_score is not None:
                    swing = abs(float(score_after) - float(previous_score))
                    if swing >= 300:
                        breakpoints.append({
                            "ply": ply,
                            "fase": _phase(ply),
                            "cambio_centipeones": round(swing, 1),
                            "evaluacion_peones": round(float(score_after) / 100.0, 2),
                            "fen": board.fen(),
                        })
                previous_score = float(score_after)
            else:
                board.push(move)

    acpl = sum(losses) / len(losses) if losses else None
    inaccuracies = [item for item in evaluations if 0.5 <= item["perdida_peones"] < 1.0]
    mistakes = [item for item in evaluations if 1.0 <= item["perdida_peones"] < 2.0]
    blunders = [item for item in evaluations if item["perdida_peones"] >= 2.0]
    return {
        "estado": "analizado",
        "profundidad": depth,
        "acpl": round(acpl, 2) if acpl is not None else None,
        "inaccuracies": inaccuracies,
        "mistakes": mistakes,
        "blunders": blunders,
        "puntos_quiebre": breakpoints,
        "posiciones_problema": [
            {
                **item,
                "tipo": (
                    "blunder" if item["perdida_peones"] >= 2.0
                    else "mistake" if item["perdida_peones"] >= 1.0
                    else "inaccuracy"
                ),
            }
            for item in evaluations
            if item["perdida_peones"] >= 0.5
        ],
        "evaluacion_salida_apertura": next(
            (item for item in evaluations if item["ply"] >= 10),
            None,
        ),
    }
