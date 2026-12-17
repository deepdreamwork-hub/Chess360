"""Analisis opcional con Stockfish. No usa resultados simulados."""

from __future__ import annotations

import shutil
from pathlib import Path
import chess
import chess.engine

from .metrics import classify_phase


# Evaluations are capped at +/-10 pawns; +/-7 pawns count as a decided position.
MAX_EVAL_CP = 1000
DECIDED_EVAL_CP = 700


def _loss_in_pawns(score_before: int, score_after: int) -> float:
    score_before = max(-MAX_EVAL_CP, min(MAX_EVAL_CP, score_before))
    score_after = max(-MAX_EVAL_CP, min(MAX_EVAL_CP, score_after))
    if (
        score_before >= DECIDED_EVAL_CP
        and score_after >= DECIDED_EVAL_CP
    ) or (
        score_before <= -DECIDED_EVAL_CP
        and score_after <= -DECIDED_EVAL_CP
    ):
        return 0.0
    return max(0.0, (score_before - score_after) / 100.0)


def _score_for_player(
    score: chess.engine.PovScore,
    player: chess.Color,
) -> tuple[int, int | None]:
    player_score = score.pov(player)
    mate_in = player_score.mate() if player_score.is_mate() else None
    if mate_in is not None:
        centipawns = MAX_EVAL_CP if mate_in >= 0 else -MAX_EVAL_CP
        return centipawns, int(mate_in)

    centipawns = player_score.score(mate_score=MAX_EVAL_CP)
    if centipawns is None:
        raise ValueError("Stockfish devolvió una evaluación sin centipeones ni mate")
    centipawns = max(-MAX_EVAL_CP, min(MAX_EVAL_CP, centipawns))
    return centipawns, None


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
        endgame_reached = False

        for ply, node in enumerate(game.mainline(), start=1):
            move = node.move
            if move is None:
                continue
            phase = classify_phase(board, ply, endgame_reached)
            if board.turn == player:
                fen_before = board.fen()
                before = engine.analyse(board, chess.engine.Limit(depth=depth))
                score_before, _ = _score_for_player(before["score"], player)
                best_move = before["pv"][0] if before.get("pv") else None
                best_move_san = board.san(best_move) if best_move else None
                board.push(move)
                if board.is_checkmate():
                    score_after, mate_after = MAX_EVAL_CP, 0
                elif board.is_game_over():
                    score_after, mate_after = 0, None
                else:
                    after = engine.analyse(
                        board, chess.engine.Limit(depth=depth)
                    )
                    score_after, mate_after = _score_for_player(
                        after["score"], player
                    )
                if (
                    best_move is not None
                    and move == best_move
                    and not board.is_stalemate()
                ):
                    loss = 0.0
                else:
                    loss = _loss_in_pawns(score_before, score_after)
                losses.append(loss)
                evaluations.append({
                    "ply": ply,
                    "fase": phase,
                    "perdida_peones": round(loss, 2),
                    "evaluacion_peones": round(float(score_after) / 100.0, 2),
                    "mate_en": mate_after,
                    "fen": fen_before,
                    "mejor_jugada": (
                        {"uci": best_move.uci(), "san": best_move_san}
                        if best_move is not None
                        else None
                    ),
                })
                if previous_score is not None:
                    swing = abs(score_after - previous_score)
                    if swing >= 300:
                        breakpoints.append({
                            "ply": ply,
                            "fase": phase,
                            "cambio_centipeones": round(float(swing), 1),
                            "evaluacion_peones": round(float(score_after) / 100.0, 2),
                            "fen": board.fen(),
                        })
                previous_score = score_after
            else:
                board.push(move)
            endgame_reached = (
                endgame_reached
                or classify_phase(board, ply, endgame_reached) == "final"
            )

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
