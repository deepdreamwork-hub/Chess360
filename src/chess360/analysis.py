"""Calculo puro de partidas PGN y metricas serializables."""

from __future__ import annotations

from collections import Counter
from datetime import date, datetime
from math import isfinite
from pathlib import Path
from typing import Any, Iterable
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import chess
import chess.pgn
import numpy as np

from .pgn_loader import iter_games
from .metrics import (
    add_percentages,
    analyze_heuristic_patterns,
    endgame_entry,
    game_quality,
)
from .openings import name_from_eco, repertoire_deviation
from .history import game_fingerprint, snapshot
from .study import recommend_study


TZ_UTC = ZoneInfo("UTC")
DAYS = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"]
FRANJAS = [
    "Madrugada (00-05h)",
    "Mañana (06-11h)",
    "Tarde (12-17h)",
    "Noche (18-23h)",
    "Sin hora",
]
RITMOS = [
    "bala", "blitz", "rapida", "clasica", "correspondencia", "sin_tiempo",
]


def effectiveness(wins: int, losses: int, draws: int) -> float:
    total = wins + losses + draws
    return 0.0 if total == 0 else float(((wins + 0.5 * draws) / total) * 100)


def _game_local_date(game: dict[str, Any]) -> str | None:
    return game.get("fecha_local") or game.get("fecha_argentina")


def _game_datetime(game: dict[str, Any]) -> datetime | None:
    value = game.get("date_value")
    if isinstance(value, datetime):
        return value
    raw_date = game.get("fecha_local")
    if not raw_date:
        return None
    try:
        return datetime.fromisoformat(raw_date)
    except (TypeError, ValueError):
        return None


def _chronological_games(
    games: Iterable[dict[str, Any]],
) -> list[dict[str, Any]]:
    indexed = [
        (_game_datetime(game), index, game)
        for index, game in enumerate(games)
    ]
    indexed.sort(
        key=lambda item: (
            item[0] is None,
            item[0] or datetime.max,
            item[1],
        )
    )
    return [game for _, _, game in indexed]


def _calculate_tilt(
    games: Iterable[dict[str, Any]],
    window_minutes: int,
    streak_threshold: int,
) -> dict[str, Any]:
    tilt_games = tilt_wins = tilt_losses = tilt_draws = 0
    previous_loss_at: datetime | None = None
    consecutive_losses = 0
    processing_undated = False

    for game in _chronological_games(games):
        date_value = _game_datetime(game)
        if date_value is None and not processing_undated:
            previous_loss_at = None
            consecutive_losses = 0
            processing_undated = True

        outcome = game["resultado"]
        in_tilt_window = False
        if previous_loss_at is not None and date_value is not None:
            elapsed = (date_value - previous_loss_at).total_seconds()
            in_tilt_window = 0 <= elapsed <= window_minutes * 60
        if in_tilt_window or consecutive_losses >= streak_threshold:
            tilt_games += 1
            tilt_wins += outcome == "victoria"
            tilt_losses += outcome == "derrota"
            tilt_draws += outcome == "tabla"
        if outcome == "derrota":
            previous_loss_at = date_value
            consecutive_losses += 1
        elif date_value is not None and previous_loss_at is not None:
            elapsed = (date_value - previous_loss_at).total_seconds()
            if elapsed > window_minutes * 60:
                previous_loss_at = None
            consecutive_losses = 0
        else:
            consecutive_losses = 0

    report = {
        "partidas": tilt_games,
        "victorias": tilt_wins,
        "derrotas": tilt_losses,
        "tablas": tilt_draws,
    }
    report.update({
        "victorias_pct": round(tilt_wins / tilt_games * 100, 2) if tilt_games else 0.0,
        "derrotas_pct": round(tilt_losses / tilt_games * 100, 2) if tilt_games else 0.0,
        "tablas_pct": round(tilt_draws / tilt_games * 100, 2) if tilt_games else 0.0,
    })
    return report


def _parse_elo(value: Any) -> float | None:
    if value is None:
        return None
    try:
        elo = float(value.strip() if isinstance(value, str) else value)
    except (TypeError, ValueError):
        return None
    return elo if isfinite(elo) and elo > 0 else None


def filter_report(
    report: dict[str, Any],
    start_date: date | None,
    end_date: date | None,
    rhythm: str,
    color: str,
) -> dict[str, Any]:
    filtered = []
    for game in report.get("partidas", []):
        if rhythm != "Todos" and game.get("ritmo") != rhythm:
            continue
        if color != "Todos" and game.get("color") != color:
            continue
        raw_date = _game_local_date(game)
        if (start_date is not None or end_date is not None) and not raw_date:
            continue
        if raw_date and (start_date is not None or end_date is not None):
            game_date = datetime.fromisoformat(raw_date).date()
            if start_date is not None and game_date < start_date:
                continue
            if end_date is not None and game_date > end_date:
                continue
        filtered.append(game)

    wins = sum(game["resultado"] == "victoria" for game in filtered)
    losses = sum(game["resultado"] == "derrota" for game in filtered)
    draws = sum(game["resultado"] == "tabla" for game in filtered)
    total = len(filtered)
    tilt_criteria = report.get("criterio_tilt", {})
    tilt = _calculate_tilt(
        filtered,
        tilt_criteria.get("ventana_minutos", 3),
        tilt_criteria.get("racha_derrotas", 2),
    )

    def category_counts(field: str, values: list[str]) -> dict[str, dict[str, Any]]:
        output = {}
        for value in values:
            matches = [game for game in filtered if game.get(field) == value]
            if not matches:
                continue
            won = sum(game["resultado"] == "victoria" for game in matches)
            lost = sum(game["resultado"] == "derrota" for game in matches)
            tied = sum(game["resultado"] == "tabla" for game in matches)
            count = len(matches)
            output[value] = {
                "partidas": count,
                "victorias": won,
                "derrotas": lost,
                "tablas": tied,
                "victorias_pct": round(won / count * 100, 2),
                "derrotas_pct": round(lost / count * 100, 2),
                "tablas_pct": round(tied / count * 100, 2),
            }
        return output

    colors = category_counts("color", ["Blancas", "Negras"])
    rhythms = category_counts("ritmo", RITMOS)
    elo_by_rhythm: dict[str, dict[str, Any]] = {}
    for game in filtered:
        raw_date = _game_local_date(game)
        if _parse_elo(game.get("elo_jugador")) is None or not raw_date:
            continue
        try:
            datetime.fromisoformat(raw_date)
        except (TypeError, ValueError):
            continue
        elo_by_rhythm.setdefault(game["ritmo"], {"historial": []})[
            "historial"
        ].append({
            "fecha": raw_date,
            "elo": game["elo_jugador"],
            "resultado": game["resultado"],
        })
    for values in elo_by_rhythm.values():
        values["historial"].sort(key=lambda item: item["fecha"])
        values["partidas"] = len(values["historial"])

    openings: dict[str, dict[str, int]] = {}
    for game in filtered:
        name = game.get("opening") or game.get("apertura") or "Sin clasificar"
        item = openings.setdefault(
            name,
            {"partidas": 0, "victorias": 0, "derrotas": 0, "tablas": 0},
        )
        item["partidas"] += 1
        item[{
            "victoria": "victorias",
            "derrota": "derrotas",
            "tabla": "tablas",
        }[game["resultado"]]] += 1
    opening_report = []
    for name, item in openings.items():
        opening_report.append({
            "nombre": name,
            **item,
            "victorias_pct": round(item["victorias"] / item["partidas"] * 100, 2),
            "derrotas_pct": round(item["derrotas"] / item["partidas"] * 100, 2),
            "tablas_pct": round(item["tablas"] / item["partidas"] * 100, 2),
        })
    opening_report.sort(key=lambda item: item["partidas"], reverse=True)

    heatmap: dict[str, dict[str, dict[str, int]]] = {}
    for game in filtered:
        raw_date = _game_local_date(game)
        day = (
            DAYS[datetime.fromisoformat(raw_date).weekday()]
            if raw_date and game.get("franja_horaria") != "Sin hora"
            else "Sin fecha"
        )
        period = game.get("franja_horaria", "Sin hora")
        bucket = heatmap.setdefault(day, {}).setdefault(
            period,
            {"partidas": 0, "victorias": 0, "derrotas": 0, "tablas": 0},
        )
        bucket["partidas"] += 1
        bucket[{
            "victoria": "victorias",
            "derrota": "derrotas",
            "tabla": "tablas",
        }[game["resultado"]]] += 1

    repertoire_results: dict[str, dict[str, Any]] = {}
    for game in filtered:
        name = game.get("opening") or game.get("apertura") or "Sin clasificar"
        item = repertoire_results.setdefault(
            name,
            {"partidas": 0, "desviaciones": Counter(), "ultima_teorica": Counter()},
        )
        item["partidas"] += 1
        deviation = repertoire_deviation(
            game.get("eco") or "",
            game.get("movimientos_san", []),
        )
        if deviation["desviacion"]:
            item["desviaciones"][deviation["desviacion"]] += 1
        if deviation["ultima_jugada_teorica"]:
            item["ultima_teorica"][deviation["ultima_jugada_teorica"]] += 1
    repertoire = [
        {
            "nombre": name,
            "partidas": item["partidas"],
            "desviaciones": [
                {"jugada": move, "partidas": count}
                for move, count in item["desviaciones"].most_common(10)
            ],
            "ultimas_jugadas_teoricas": [
                {"jugada": move, "partidas": count}
                for move, count in item["ultima_teorica"].most_common(10)
            ],
        }
        for name, item in repertoire_results.items()
    ]
    repertoire.sort(key=lambda item: item["partidas"], reverse=True)

    problem_positions = [
        item
        for game in filtered
        for item in game.get("posiciones_problema", [])
    ]
    captures = sum(game.get("capturas", 0) for game in filtered)
    checks = sum(game.get("jaques", 0) for game in filtered)
    castled = sum(
        bool(game.get("patrones", {}).get("enroque", {}).get("ply"))
        for game in filtered
    )
    preferred_rhythm = max(
        rhythms,
        key=lambda name: rhythms[name]["partidas"],
        default="sin_tiempo",
    )
    preferred_share = (
        rhythms.get(preferred_rhythm, {}).get("partidas", 0) / total * 100
        if total else 0
    )
    filtered_report = dict(report)
    filtered_report.update({
        "partidas_totales": total,
        "victorias": wins,
        "derrotas": losses,
        "tablas": draws,
        "efectividad_pct": round((wins + 0.5 * draws) / total * 100, 2)
        if total else 0,
        "por_color": colors,
        "por_ritmo": rhythms,
        "elo_por_ritmo": elo_by_rhythm,
        "rendimiento_opening": opening_report,
        "repertorio": repertoire,
        "mapa_calor": heatmap,
        "tilt": tilt,
        "posiciones_problema": problem_positions,
        "puntos_quiebre_motor": [
            item
            for game in filtered
            for item in game.get("motor", {}).get("puntos_quiebre", [])
        ],
        "perfil_estilo": {
            "agresividad_tactica": round(
                min(100.0, (captures + checks) / total * 10), 1
            ) if total else 0,
            "capturas_por_partida": round(captures / total, 2) if total else 0,
            "jaques_por_partida": round(checks / total, 2) if total else 0,
            "solidez_enroque_pct": round(castled / total * 100, 2) if total else 0,
            "ritmo_preferido": preferred_rhythm,
            "conversion_final_pct": round(wins / total * 100, 2) if total else 0,
            "efectividad_pct": round((wins + 0.5 * draws) / total * 100, 2)
            if total else 0,
            "preferencia_ritmo_pct": round(preferred_share, 2),
        },
        "partidas": filtered,
    })
    filtered_report["plan_estudio"] = recommend_study(filtered_report)
    return filtered_report


def numpy_stats(values: Iterable[float]) -> dict[str, Any]:
    array = np.asarray([float(value) for value in values], dtype=float)
    array = array[np.isfinite(array)]
    if array.size == 0:
        return {"n": 0, "promedio": None, "mediana": None, "desvio": None,
                "minimo": None, "maximo": None, "p25": None, "p75": None}
    return {
        "n": int(array.size),
        "promedio": float(np.mean(array)),
        "mediana": float(np.median(array)),
        "desvio": float(np.std(array)),
        "minimo": float(np.min(array)),
        "maximo": float(np.max(array)),
        "p25": float(np.percentile(array, 25)),
        "p75": float(np.percentile(array, 75)),
    }


def classify_time_control(control: str | None, incidents: list[str]) -> str:
    """Clasifica el reloj PGN estimando segundos como base + 40 incrementos.

    Menos de 180 segundos es bala; de 180 a menos de 600, blitz; de 600 a
    1800 inclusive, rapida; y más de 1800, clasica. En controles jugadas/
    segundos, 3600 segundos o más por jugada es correspondencia; las etapas
    más cortas usan la misma fórmula. Solo se toma la primera etapa separada
    por dos puntos.
    """
    if control is None or (
        isinstance(control, str) and control.strip() in {"", "-", "?", "*"}
    ):
        return "sin_tiempo"
    try:
        if not isinstance(control, str):
            raise TypeError("TimeControl debe ser texto")
        stage = control.split(":", 1)[0].strip()
        base, separator, increment_text = stage.partition("+")
        if "+" in increment_text:
            raise ValueError("incremento invalido")
        increment = float(increment_text) if separator else 0.0
        if not isfinite(increment) or increment < 0:
            raise ValueError("incremento negativo o no finito")

        if "/" in base:
            moves_text, base_text = base.split("/", 1)
            moves = float(moves_text)
            base_seconds = float(base_text)
            if (
                not isfinite(moves)
                or not isfinite(base_seconds)
                or moves <= 0
                or not moves.is_integer()
                or base_seconds < 0
            ):
                raise ValueError("etapa por bloques invalida")
            if base_seconds / moves >= 3600:
                return "correspondencia"
        else:
            base_seconds = float(base)
            if not isfinite(base_seconds) or base_seconds < 0:
                raise ValueError("tiempo base negativo o no finito")

        estimated_seconds = base_seconds + 40 * increment
        if not isfinite(estimated_seconds):
            raise ValueError("tiempo estimado no finito")
        if estimated_seconds < 180:
            return "bala"
        if estimated_seconds < 600:
            return "blitz"
        if estimated_seconds <= 1800:
            return "rapida"
        return "clasica"
    except (ValueError, TypeError) as exc:
        incidents.append(f"TimeControl invalido ('{control}'): {exc}")
        return "sin_tiempo"


def platform(headers: chess.pgn.Headers) -> str:
    text = f"{headers.get('Site', '')} {headers.get('Link', '')}".lower()
    if "lichess" in text:
        return "lichess"
    if "chess.com" in text:
        return "chess.com"
    return "otra"


def local_date(
    headers: chess.pgn.Headers,
    incidents: list[str],
    user_timezone: ZoneInfo,
) -> tuple[datetime | None, str]:
    date_text = (headers.get("Date") or "").strip()
    utc_date = (headers.get("UTCDate") or "").strip()
    hour_text = (headers.get("EndTime") or headers.get("UTCTime") or "").strip()
    date_text = utc_date if utc_date not in {"", "????.??.??"} else date_text
    if date_text in {"", "????.??.??"}:
        return None, "Sin hora"

    hour_text = hour_text.split(" ")[0].strip()
    if hour_text in {"", "??:??:??"}:
        try:
            datetime.strptime(date_text, "%Y.%m.%d")
            return None, "Sin hora"
        except ValueError as exc:
            incidents.append(f"Fecha invalida ('{date_text}'): {exc}")
            return None, "Sin hora"
    try:
        utc = datetime.strptime(
            f"{date_text} {hour_text}", "%Y.%m.%d %H:%M:%S"
        ).replace(tzinfo=TZ_UTC)
        local = utc.astimezone(user_timezone)
        hour = local.hour
        if hour < 6:
            return local, "Madrugada (00-05h)"
        if hour < 12:
            return local, "Mañana (06-11h)"
        if hour < 18:
            return local, "Tarde (12-17h)"
        return local, "Noche (18-23h)"
    except ValueError as exc:
        incidents.append(f"Fecha/hora invalida ('{date_text} {hour_text}'): {exc}")
        return None, "Sin hora"


def moving_effectiveness(results: Iterable[str], window: int = 10) -> dict[str, Any]:
    points: list[float] = []
    moving: list[float] = []
    streak = 0
    max_wins = 0
    max_losses = 0
    for index, result in enumerate(results):
        if result == "victoria":
            streak = streak + 1 if streak > 0 else 1
            max_wins = max(max_wins, streak)
            points.append(1.0)
        elif result == "derrota":
            streak = streak - 1 if streak < 0 else -1
            max_losses = max(max_losses, abs(streak))
            points.append(0.0)
        else:
            streak = 0
            points.append(0.5)
        start = max(0, index - max(1, window) + 1)
        chunk = points[start:index + 1]
        moving.append(float(sum(chunk) / len(chunk) * 100))
    return {
        "racha_actual": streak,
        "racha_max_victorias": max_wins,
        "racha_max_derrotas": max_losses,
        "efectividad_movil": moving,
    }


def _opening_deviation_fen(
    game: chess.pgn.Game,
    is_white: bool,
    deviation_ply: int,
) -> str:
    board = game.board()
    player_color = chess.WHITE if is_white else chess.BLACK
    for ply, node in enumerate(game.mainline(), start=1):
        if ply == deviation_ply:
            if board.turn != player_color:
                board.push(node.move)
            return board.fen()
        board.push(node.move)
    raise ValueError(f"No se encontró la jugada de desviación en ply {deviation_ply}")


def analyze_game(
    game: chess.pgn.Game,
    is_white: bool,
    incidents: list[str],
    opening_plies: int = 4,
) -> dict[str, Any]:
    player_color = chess.WHITE if is_white else chess.BLACK
    board = game.board()
    opening_moves: list[str] = []
    san_moves: list[str] = []
    critical_positions: list[dict[str, Any]] = []
    clocks: list[float] = []
    captures = checks = promotions = 0
    plies = 0

    for ply, node in enumerate(game.mainline(), start=1):
        move = node.move
        if move is None:
            continue
        san = board.san(move)
        san_moves.append(san)
        is_capture = board.is_capture(move)
        gives_check = board.gives_check(move)
        is_promotion = move.promotion is not None

        if ply <= max(1, opening_plies):
            opening_moves.append(san)
        captures += int(is_capture)
        checks += int(gives_check)
        promotions += int(is_promotion)

        if board.turn == player_color:
            try:
                clock = node.clock()
                if clock is not None:
                    clocks.append(float(clock))
            except (ValueError, TypeError) as exc:
                incidents.append(f"Error leyendo reloj en ply {ply}: {exc}")

        board.push(move)
        plies = ply

        if ply <= max(1, opening_plies) or is_capture or gives_check or is_promotion:
            critical_positions.append({
                "ply": ply,
                "movimiento": san,
                "uci": move.uci(),
                "desde": chess.square_name(move.from_square),
                "hasta": chess.square_name(move.to_square),
                "motivo": (
                    "apertura" if ply <= max(1, opening_plies)
                    else "jaque" if gives_check
                    else "captura" if is_capture
                    else "coronacion"
                ),
                "fen": board.fen(),
            })

    try:
        final_board = game.end().board()
        final_fen = final_board.fen()
        is_mate = final_board.is_checkmate()
        is_stalemate = final_board.is_stalemate()
    except Exception as exc:
        incidents.append(f"Error inspeccionando tablero final: {exc}")
        final_fen = board.fen()
        is_mate = is_stalemate = False

    final_clock = clocks[-1] if clocks else None
    initial_clock = clocks[0] if clocks else None
    clock_consumed = (
        initial_clock - final_clock
        if (
            initial_clock is not None
            and final_clock is not None
            and len(clocks) >= 2
            and initial_clock >= final_clock
        )
        else None
    )
    opening = " ".join(opening_moves) if opening_moves else "Sin jugadas"
    return {
        "plies": plies,
        "jugadas_completas": float(max(1, board.fullmove_number)),
        "capturas": captures,
        "jaques": checks,
        "coronaciones": promotions,
        "reloj_final_seg": final_clock,
        "consumo_reloj_seg": clock_consumed,
        "apertura": opening,
        "movimientos_san": san_moves,
        "final": {"mate": is_mate, "ahogado": is_stalemate, "fen": final_fen},
        "posiciones_fen": critical_positions,
    }


def analyze_pgn(
    pgn_path: str | Path,
    username: str,
    opening_plies: int = 4,
    moving_window: int = 10,
    stockfish_path: str | None = None,
    engine_depth: int = 12,
    tilt_window_minutes: int = 3,
    tilt_streak: int = 2,
    timezone_name: str = "UTC",
) -> dict[str, Any]:
    """Procesa un PGN completo y devuelve datos JSON serializables."""
    try:
        user_timezone = ZoneInfo(timezone_name)
    except (ZoneInfoNotFoundError, TypeError) as exc:
        raise ValueError(f"Zona horaria IANA no válida: {timezone_name}") from exc
    path = Path(pgn_path)
    target = username.strip().lower()
    incidents: list[str] = []
    platforms: Counter[str] = Counter()
    opening_counts: Counter[str] = Counter()
    eco_counts: Counter[str] = Counter()
    eco_results: dict[str, dict[str, int]] = {}
    opening_results: dict[str, dict[str, int]] = {}
    repertoire_results: dict[str, dict[str, Any]] = {}
    elo_by_rhythm: dict[str, list[dict[str, Any]]] = {}
    elo_history: list[dict[str, Any]] = []
    heatmap: dict[str, dict[str, int]] = {}
    endgame_results: dict[str, dict[str, int]] = {}
    time_by_rhythm: dict[str, dict[str, list[float]]] = {}
    discarded_games: list[dict[str, Any]] = []
    seen_fingerprints: set[str] = set()
    games: list[dict[str, Any]] = []
    moves = []
    elo_diffs = []
    elo_moves = []
    clocks_won = []
    clocks_lost = []
    clocks_consumed = []
    wins = losses = draws = 0
    wins_white = losses_white = draws_white = 0
    wins_black = losses_black = draws_black = 0
    captures = checks = promotions = 0
    losses_by_end = {"jaque mate": 0, "tiempo": 0, "abandono": 0, "otro": 0}
    days = {day: {"partidas": 0, "victorias": 0, "derrotas": 0, "tablas": 0}
            for day in DAYS + ["Sin fecha"]}
    franges = {frange: {"partidas": 0, "victorias": 0, "derrotas": 0, "tablas": 0}
               for frange in FRANJAS}
    rhythms = {rhythm: {"partidas": 0, "victorias": 0, "derrotas": 0, "tablas": 0}
               for rhythm in RITMOS}
    colors = {
        "Blancas": {"partidas": 0, "victorias": 0, "derrotas": 0, "tablas": 0},
        "Negras": {"partidas": 0, "victorias": 0, "derrotas": 0, "tablas": 0},
    }

    game_number = 0
    available_players: set[str] = set()
    for game, load_incident in iter_games(path):
        if load_incident is not None:
            incidents.append(load_incident)
        if game is None:
            continue
        game_number += 1
        white = (game.headers.get("White") or "Desconocido").strip()
        black = (game.headers.get("Black") or "Desconocido").strip()
        available_players.update({white, black})
        if target not in {white.lower(), black.lower()}:
            continue
        result = (game.headers.get("Result") or "*").strip()
        if result not in {"1-0", "0-1", "1/2-1/2"}:
            continue

        quality = game_quality(game)
        if not quality["valida"]:
            discarded_games.append({
                "numero": game_number,
                "motivo": quality["motivo"],
                "plies": quality["plies"],
                "white": white,
                "black": black,
            })
            incidents.append(
                f"PGN partida {game_number}: omitida ({quality['motivo']}, "
                f"{quality['plies']} plies)"
            )
            continue

        fingerprint = game_fingerprint(game)
        if fingerprint in seen_fingerprints:
            discarded_games.append({
                "numero": game_number,
                "motivo": "duplicada",
                "plies": quality["plies"],
                "white": white,
                "black": black,
            })
            continue
        seen_fingerprints.add(fingerprint)

        platforms_detectada = platform(game.headers)
        platforms[platforms_detectada] += 1
        eco_code = (game.headers.get("ECO") or "").strip()
        eco_url = (game.headers.get("ECOUrl") or "").strip()
        opening_name = name_from_eco(eco_code, eco_url)
        if eco_code:
            eco_counts[eco_code] += 1
        is_white = white.lower() == target
        outcome = (
            "victoria" if ((is_white and result == "1-0") or
                           (not is_white and result == "0-1"))
            else "derrota" if ((is_white and result == "0-1") or
                               (not is_white and result == "1-0"))
            else "tabla"
        )
        white_elo = _parse_elo(game.headers.get("WhiteElo"))
        black_elo = _parse_elo(game.headers.get("BlackElo"))
        elo_diff = (
            white_elo - black_elo if is_white else black_elo - white_elo
        ) if white_elo is not None and black_elo is not None else None
        rhythm = classify_time_control(game.headers.get("TimeControl", "-"), incidents)
        player_elo = white_elo if is_white else black_elo

        if outcome == "victoria":
            wins += 1
        elif outcome == "derrota":
            losses += 1
        else:
            draws += 1
        if elo_diff is not None:
            elo_diffs.append(elo_diff)

        color_name = "Blancas" if is_white else "Negras"
        if is_white:
            wins_white += outcome == "victoria"
            losses_white += outcome == "derrota"
            draws_white += outcome == "tabla"
        else:
            wins_black += outcome == "victoria"
            losses_black += outcome == "derrota"
            draws_black += outcome == "tabla"

        date_value, frange = local_date(game.headers, incidents, user_timezone)
        if date_value is not None and date_value.tzinfo is not None:
            date_value = date_value.astimezone(user_timezone).replace(tzinfo=None)
        day = (
            DAYS[date_value.weekday()]
            if date_value is not None and frange != "Sin hora"
            else "Sin fecha"
        )
        for collection, key in ((days, day), (franges, frange)):
            collection[key]["partidas"] += 1
            collection[key][{"victoria": "victorias", "derrota": "derrotas",
                             "tabla": "tablas"}[outcome]] += 1
        heat_key = day
        heatmap.setdefault(heat_key, {}).setdefault(
            frange, {"partidas": 0, "victorias": 0, "derrotas": 0, "tablas": 0}
        )
        heatmap[heat_key][frange]["partidas"] += 1
        heatmap[heat_key][frange][
            {"victoria": "victorias", "derrota": "derrotas", "tabla": "tablas"}[outcome]
        ] += 1

        if date_value is not None and player_elo is not None:
            elo_history.append({
                "fecha": date_value.isoformat(),
                "elo": player_elo,
                "resultado": outcome,
                "ritmo": rhythm,
            })
            elo_by_rhythm.setdefault(rhythm, []).append({
                "fecha": date_value.isoformat(),
                "elo": player_elo,
                "resultado": outcome,
            })

        if eco_code:
            bucket = eco_results.setdefault(
                eco_code, {"partidas": 0, "victorias": 0, "derrotas": 0, "tablas": 0}
            )
            bucket["partidas"] += 1
            bucket[{"victoria": "victorias", "derrota": "derrotas",
                    "tabla": "tablas"}[outcome]] += 1

        rhythms[rhythm]["partidas"] += 1
        rhythms[rhythm][{"victoria": "victorias", "derrota": "derrotas",
                         "tabla": "tablas"}[outcome]] += 1
        colors[color_name]["partidas"] += 1
        colors[color_name][{"victoria": "victorias", "derrota": "derrotas",
                            "tabla": "tablas"}[outcome]] += 1

        game_analysis = analyze_game(game, is_white, incidents, opening_plies)
        patterns = analyze_heuristic_patterns(game, is_white)
        game_analysis["patrones"] = patterns
        for phase, data in patterns["tiempo_por_fase"].items():
            average = data.get("promedio_seg")
            if average is not None:
                time_by_rhythm.setdefault(rhythm, {}).setdefault(phase, []).append(
                    average
                )
        header_opening = (game.headers.get("Opening") or "").strip()
        opening_name = header_opening or opening_name
        opening_key = opening_name
        opening_bucket = opening_results.setdefault(
            opening_key,
            {"partidas": 0, "victorias": 0, "derrotas": 0, "tablas": 0},
        )
        opening_bucket["partidas"] += 1
        opening_bucket[{"victoria": "victorias", "derrota": "derrotas",
                        "tabla": "tablas"}[outcome]] += 1
        game_analysis["opening"] = opening_name or None
        deviation = repertoire_deviation(
            eco_code,
            game_analysis["movimientos_san"],
        )
        repertoire_bucket = repertoire_results.setdefault(
            opening_key,
            {
                "partidas": 0,
                "desviaciones": Counter(),
                "ultima_teorica": Counter(),
            },
        )
        repertoire_bucket["partidas"] += 1
        if deviation["desviacion"]:
            repertoire_bucket["desviaciones"][deviation["desviacion"]] += 1
        if deviation["ultima_jugada_teorica"]:
            repertoire_bucket["ultima_teorica"][
                deviation["ultima_jugada_teorica"]
            ] += 1

        if stockfish_path:
            try:
                from .engine import find_stockfish, analyze_with_stockfish

                resolved = find_stockfish(stockfish_path)
                if resolved:
                    game_analysis["motor"] = analyze_with_stockfish(
                        game, is_white, resolved, engine_depth
                    )
                else:
                    game_analysis["motor"] = {
                        "estado": "no_disponible",
                        "motivo": f"No existe Stockfish en '{stockfish_path}'",
                    }
            except Exception as exc:
                incidents.append(
                    f"Stockfish partida {game_number}: {exc}"
                )
                game_analysis["motor"] = {
                    "estado": "error",
                    "motivo": str(exc),
                }
        else:
            game_analysis["motor"] = {
                "estado": "no_solicitado",
                "motivo": "No se proporciono una ruta de Stockfish",
            }
        entry = endgame_entry(game)
        game_analysis["entrada_final"] = entry
        endgame_category = entry["categoria"]
        end_bucket = endgame_results.setdefault(
            endgame_category,
            {"partidas": 0, "victorias": 0, "derrotas": 0, "tablas": 0},
        )
        end_bucket["partidas"] += 1
        end_bucket[{"victoria": "victorias", "derrota": "derrotas",
                    "tabla": "tablas"}[outcome]] += 1

        final_clock = game_analysis["reloj_final_seg"]
        problem_positions = []
        motor = game_analysis.get("motor", {})
        for item in motor.get("posiciones_problema", []):
            problem_positions.append({
                "partida": game_number,
                "tipo": item["tipo"],
                "ply": item["ply"],
                "fase": item["fase"],
                "fen": item["fen"],
                "perdida_peones": item["perdida_peones"],
                "mejor_jugada": item.get("mejor_jugada"),
            })
        if outcome == "derrota" and final_clock is not None and final_clock < 10:
            problem_positions.append({
                "partida": game_number,
                "tipo": "presion_reloj",
                "ply": game_analysis["plies"],
                "fase": "final",
                "fen": game_analysis["final"]["fen"],
                "perdida_peones": None,
            })
        if outcome == "derrota" and entry["detectado"]:
            problem_positions.append({
                "partida": game_number,
                "tipo": "entrada_final_perdida",
                "ply": entry["ply"],
                "fase": entry["fase"],
                "fen": entry["fen"],
                "perdida_peones": None,
            })
        if deviation["linea_conocida"] and deviation["desviacion"]:
            deviation_ply = (deviation["ply_teorico"] or 0) + 1
            problem_positions.append({
                "partida": game_number,
                "tipo": "desviacion_apertura",
                "ply": deviation_ply,
                "fase": "apertura",
                "fen": _opening_deviation_fen(game, is_white, deviation_ply),
                "perdida_peones": None,
            })
        game_analysis["posiciones_problema"] = problem_positions
        moves.append(game_analysis["jugadas_completas"])
        if elo_diff is not None:
            elo_moves.append(game_analysis["jugadas_completas"])
        captures += game_analysis["capturas"]
        checks += game_analysis["jaques"]
        promotions += game_analysis["coronaciones"]
        opening_counts[game_analysis["apertura"]] += 1

        consumed = game_analysis["consumo_reloj_seg"]
        if consumed is not None:
            clocks_consumed.append(consumed)
        if outcome == "victoria" and final_clock is not None:
            clocks_won.append(final_clock)
        if outcome == "derrota" and final_clock is not None:
            clocks_lost.append(final_clock)
        if outcome == "derrota":
            termination = (game.headers.get("Termination") or "").lower()
            if "jaque mate" in termination or "checkmate" in termination:
                losses_by_end["jaque mate"] += 1
            elif "tiempo" in termination or "time" in termination:
                losses_by_end["tiempo"] += 1
            elif "abandono" in termination or "desistimiento" in termination or "resignation" in termination:
                losses_by_end["abandono"] += 1
            else:
                losses_by_end["otro"] += 1

        games.append({
            "numero": game_number,
            "color": color_name,
            "resultado": outcome,
            "eco": eco_code or None,
            "eco_url": eco_url or None,
            "huella": fingerprint,
            "ritmo": rhythm,
            "elo_jugador": player_elo,
            "fecha_pgn": (
                (game.headers.get("UTCDate") or game.headers.get("Date") or "").strip()
                or None
            ),
            "fecha_local": (
                date_value.isoformat() if date_value is not None else None
            ),
            "franja_horaria": frange,
            **game_analysis,
        })

    total = wins + losses + draws
    if total == 0:
        return {
            "usuario": username,
            "plataforma_principal": None,
            "partidas_totales": 0,
            "partidas": [],
            "partidas_descartadas": discarded_games,
            "partidas_descartadas_total": len(discarded_games),
            "incidencias": incidents,
            "error": (
                f"No se encontraron partidas para el usuario '{username}'. "
                f"Jugadores detectados: {', '.join(sorted(available_players)) or 'ninguno'}."
            ),
        }

    platform_counts = platforms
    platform_name = (
        platform_counts.most_common(1)[0][0] if platform_counts else "otra"
    )
    elo_array = np.asarray(elo_diffs, dtype=float)
    move_array = np.asarray(elo_moves, dtype=float)
    correlation = 0.0
    if elo_array.size >= 2 and move_array.size >= 2:
        if np.std(elo_array) > 0 and np.std(move_array) > 0:
            correlation = float(np.corrcoef(elo_array, move_array)[0, 1])

    ordered_games = _chronological_games(games)
    streak = moving_effectiveness(
        (game["resultado"] for game in ordered_games),
        moving_window,
    )
    elo_history.sort(key=lambda item: item["fecha"])
    eco_report = []
    for code, counts in eco_results.items():
        row = add_percentages({code: counts})[code]
        eco_report.append({
            "codigo": code,
            "nombre": name_from_eco(code),
            **row,
        })
    eco_report.sort(key=lambda item: item["partidas"], reverse=True)

    opening_report = []
    for name, counts in opening_results.items():
        row = add_percentages({name: counts})[name]
        opening_report.append({"nombre": name, **row})
    opening_report.sort(key=lambda item: item["partidas"], reverse=True)

    tilt_report = _calculate_tilt(
        games,
        tilt_window_minutes,
        tilt_streak,
    )

    endgame_report = []
    for category, counts in endgame_results.items():
        row = add_percentages({category: counts})[category]
        row["conversion_pct"] = row["victorias_pct"]
        row["salvacion_pct"] = round(
            counts["tablas"] / (counts["derrotas"] + counts["tablas"]) * 100,
            2,
        ) if counts["derrotas"] + counts["tablas"] else 0.0
        endgame_report.append({"categoria": category, **row})
    endgame_report.sort(key=lambda item: item["partidas"], reverse=True)

    repertoire_report = []
    for name, data in repertoire_results.items():
        repertoire_report.append({
            "nombre": name,
            "partidas": data["partidas"],
            "desviaciones": [
                {"jugada": move, "partidas": count}
                for move, count in data["desviaciones"].most_common(10)
            ],
            "ultimas_jugadas_teoricas": [
                {"jugada": move, "partidas": count}
                for move, count in data["ultima_teorica"].most_common(10)
            ],
        })
    repertoire_report.sort(key=lambda item: item["partidas"], reverse=True)

    elo_rhythm_report = {}
    for rhythm_name, history in elo_by_rhythm.items():
        history.sort(key=lambda item: item["fecha"])
        values = [item["elo"] for item in history]
        elo_rhythm_report[rhythm_name] = {
            "partidas": len(history),
            "elo_inicial": values[0] if values else None,
            "elo_final": values[-1] if values else None,
            "variacion": values[-1] - values[0] if len(values) >= 2 else 0,
            "historial": history,
        }

    time_rhythm_report = {}
    for rhythm_name, phases in time_by_rhythm.items():
        time_rhythm_report[rhythm_name] = {
            phase: {
                "promedio_seg": round(sum(values) / len(values), 2),
                "movimientos": len(values),
            }
            for phase, values in phases.items()
        }

    problem_positions = [
        item
        for game in games
        for item in game.get("posiciones_problema", [])
    ]
    engine_breakpoints = [
        item
        for game in games
        for item in game.get("motor", {}).get("puntos_quiebre", [])
    ]
    castled = sum(
        bool(game.get("patrones", {}).get("enroque", {}).get("ply"))
        for game in games
    )
    preferred_rhythm = max(
        rhythms,
        key=lambda name: rhythms[name]["partidas"],
    ) if rhythms else "sin_tiempo"
    final_wins = next(
        (item["victorias"] for item in endgame_report if item["categoria"] != "sin_final_detectado"),
        0,
    )
    style_profile = {
        "agresividad_tactica": round(
            min(100.0, (captures + checks) / total * 10), 1
        ),
        "capturas_por_partida": round(captures / total, 2),
        "jaques_por_partida": round(checks / total, 2),
        "solidez_enroque_pct": round(castled / total * 100, 2),
        "ritmo_preferido": preferred_rhythm,
        "conversion_final_pct": round(
            final_wins / max(1, sum(item["partidas"] for item in endgame_report)) * 100,
            2,
        ),
        "efectividad_pct": effectiveness(wins, losses, draws),
    }

    report = {
        "usuario": username,
        "zona_horaria": timezone_name,
        "plataforma_principal": platform_name,
        "partidas_totales": total,
        "victorias": wins,
        "derrotas": losses,
        "tablas": draws,
        "efectividad_pct": effectiveness(wins, losses, draws),
        "victorias_pct": float(wins / total * 100),
        "efectividad_blancas_pct": effectiveness(wins_white, losses_white, draws_white),
        "efectividad_negras_pct": effectiveness(wins_black, losses_black, draws_black),
        "por_dia": days,
        "por_franja": franges,
        "por_ritmo": add_percentages(rhythms),
        "por_color": add_percentages(colors),
        "evolucion_elo": elo_history,
        "elo_por_ritmo": elo_rhythm_report,
        "rendimiento_eco": eco_report,
        "rendimiento_opening": opening_report,
        "mapa_calor": heatmap,
        "tilt": tilt_report,
        "criterio_tilt": {
            "ventana_minutos": tilt_window_minutes,
            "racha_derrotas": tilt_streak,
        },
        "finales": endgame_report,
        "tiempo_por_ritmo": time_rhythm_report,
        "repertorio": repertoire_report,
        "posiciones_problema": problem_positions,
        "puntos_quiebre_motor": engine_breakpoints,
        "perfil_estilo": style_profile,
        "duracion": numpy_stats(moves),
        "elo": numpy_stats(elo_diffs),
        "reloj_ganadas": numpy_stats(clocks_won),
        "reloj_perdidas": numpy_stats(clocks_lost),
        "consumo_reloj": numpy_stats(clocks_consumed),
        "correlacion_elo_duracion": correlation,
        "tacticas": {
            "capturas": captures,
            "jaques": checks,
            "coronaciones": promotions,
            "capturas_por_partida": float(captures / total),
            "jaques_por_partida": float(checks / total),
            "coronaciones_por_partida": float(promotions / total),
        },
        "desenlaces_derrota": losses_by_end,
        "aperturas": [
            {"secuencia": sequence, "partidas": count}
            for sequence, count in opening_counts.most_common()
        ],
        "eco": [
            {"codigo": code, "partidas": count}
            for code, count in eco_counts.most_common()
        ],
        "partidas_descartadas": discarded_games,
        "partidas_descartadas_total": len(discarded_games),
        **streak,
        "partidas": games,
        "incidencias": incidents,
    }
    report["snapshot"] = snapshot(report)
    report["plan_estudio"] = recommend_study(report)
    return report
