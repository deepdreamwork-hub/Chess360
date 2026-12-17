"""Snapshots, deduplicacion y comparacion de historiales."""

from __future__ import annotations

from collections import Counter
from datetime import date, datetime
from hashlib import sha256
from math import isfinite
from typing import Any

from .metrics import add_percentages


def _valid_elo(value: Any) -> float | None:
    if value is None:
        return None
    try:
        elo = float(value.strip() if isinstance(value, str) else value)
    except (TypeError, ValueError):
        return None
    return elo if isfinite(elo) and elo > 0 else None


def game_fingerprint(game: Any) -> str:
    headers = game.headers
    first_moves = []
    for node in game.mainline():
        if node.move is None:
            continue
        first_moves.append(node.san())
        if len(first_moves) == 8:
            break
    identity = "|".join([
        headers.get("Site", ""),
        headers.get("UTCDate", headers.get("Date", "")),
        headers.get("UTCTime", headers.get("EndTime", "")),
        headers.get("White", ""),
        headers.get("Black", ""),
        headers.get("Result", ""),
        " ".join(first_moves),
    ])
    return sha256(identity.encode("utf-8")).hexdigest()


def snapshot(report: dict[str, Any], label: str | None = None) -> dict[str, Any]:
    return {
        "label": label or datetime.now().isoformat(timespec="seconds"),
        "creado": datetime.now().isoformat(timespec="seconds"),
        "zona_horaria": report.get("zona_horaria", "UTC"),
        "partidas": report.get("partidas_totales", 0),
        "victorias": report.get("victorias", 0),
        "derrotas": report.get("derrotas", 0),
        "tablas": report.get("tablas", 0),
        "efectividad_pct": report.get("efectividad_pct", 0),
        "por_ritmo": report.get("por_ritmo", {}),
        "por_color": report.get("por_color", {}),
        "finales": report.get("finales", []),
        "tilt": report.get("tilt", {}),
    }


def compare_snapshots(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    return {
        "desde": before.get("label"),
        "hasta": after.get("label"),
        "partidas": after.get("partidas", 0) - before.get("partidas", 0),
        "efectividad_puntos": round(
            after.get("efectividad_pct", 0) - before.get("efectividad_pct", 0),
            2,
        ),
        "victorias": after.get("victorias", 0) - before.get("victorias", 0),
        "derrotas": after.get("derrotas", 0) - before.get("derrotas", 0),
        "tablas": after.get("tablas", 0) - before.get("tablas", 0),
    }


def compare_periods(
    report: dict[str, Any],
    first_start: date,
    first_end: date,
    second_start: date,
    second_end: date,
) -> dict[str, Any]:
    """Compara resultados y cambios de Elo en dos rangos locales."""
    periods = []
    for start, end in ((first_start, first_end), (second_start, second_end)):
        if start > end:
            raise ValueError("La fecha inicial debe ser anterior o igual a la final.")
        games = []
        for game in report.get("partidas", []):
            raw_date = game.get("fecha_local") or game.get("fecha_argentina")
            if not raw_date:
                continue
            game_date = datetime.fromisoformat(raw_date).date()
            if start <= game_date <= end:
                games.append(game)

        wins = sum(game.get("resultado") == "victoria" for game in games)
        losses = sum(game.get("resultado") == "derrota" for game in games)
        draws = sum(game.get("resultado") == "tabla" for game in games)
        total = len(games)
        ratings = []
        for game in games:
            elo = _valid_elo(game.get("elo_jugador"))
            if elo is not None:
                ratings.append((
                    game.get("fecha_local") or game.get("fecha_argentina"),
                    elo,
                ))
        ratings.sort(key=lambda item: item[0])
        first_rating = ratings[0][1] if ratings else None
        last_rating = ratings[-1][1] if ratings else None
        engine_games = []
        for game in games:
            motor = game.get("motor") or {}
            if motor.get("estado") == "analizado" and motor.get("acpl") is not None:
                engine_games.append(motor)
        acpl_values = [motor["acpl"] for motor in engine_games]
        blunders = sum(len(motor.get("blunders") or []) for motor in engine_games)
        periods.append({
            "desde": start.isoformat(),
            "hasta": end.isoformat(),
            "partidas": total,
            "victorias": wins,
            "derrotas": losses,
            "tablas": draws,
            "efectividad_pct": round((wins + 0.5 * draws) / total * 100, 2)
            if total else 0.0,
            "elo_inicial": first_rating,
            "elo_final": last_rating,
            "variacion_elo": (
                last_rating - first_rating
                if len(ratings) >= 2
                else None
            ),
            "partidas_con_motor": len(engine_games),
            "acpl_promedio": round(sum(acpl_values) / len(acpl_values), 2)
            if acpl_values else None,
            "blunders_por_partida": round(blunders / len(engine_games), 2)
            if engine_games else None,
        })

    first, second = periods
    return {
        "periodos": periods,
        "diferencias": {
            "partidas": second["partidas"] - first["partidas"],
            "victorias": second["victorias"] - first["victorias"],
            "derrotas": second["derrotas"] - first["derrotas"],
            "tablas": second["tablas"] - first["tablas"],
            "efectividad_puntos": round(
                second["efectividad_pct"] - first["efectividad_pct"], 2
            ),
            "variacion_elo_puntos": (
                round(second["variacion_elo"] - first["variacion_elo"], 2)
                if (
                    first["variacion_elo"] is not None
                    and second["variacion_elo"] is not None
                )
                else None
            ),
            "acpl_puntos": (
                round(second["acpl_promedio"] - first["acpl_promedio"], 2)
                if (
                    first["acpl_promedio"] is not None
                    and second["acpl_promedio"] is not None
                )
                else None
            ),
            "blunders_por_partida": (
                round(
                    second["blunders_por_partida"]
                    - first["blunders_por_partida"],
                    2,
                )
                if (
                    first["blunders_por_partida"] is not None
                    and second["blunders_por_partida"] is not None
                )
                else None
            ),
        },
    }


def deduplicate_reports(reports: list[dict[str, Any]]) -> dict[str, Any]:
    seen: set[str] = set()
    games = []
    for report in reports:
        for game in report.get("partidas", []):
            fingerprint = game.get("huella")
            if fingerprint and fingerprint not in seen:
                seen.add(fingerprint)
                games.append(game)
    return {
        "partidas_totales": len(games),
        "duplicadas_omitidas": sum(
            len(report.get("partidas", [])) for report in reports
        ) - len(games),
        "partidas": games,
    }


def merge_reports(reports: list[dict[str, Any]]) -> dict[str, Any]:
    """Combina informes, elimina huellas duplicadas y recalcula agregados."""
    deduplicated = deduplicate_reports(reports)
    games = deduplicated["partidas"]
    if not games:
        return {
            "partidas_totales": 0,
            "partidas": [],
            "duplicadas_omitidas": deduplicated["duplicadas_omitidas"],
        }

    outcomes = Counter()
    colors: dict[str, Counter] = {
        "Blancas": Counter(),
        "Negras": Counter(),
    }
    rhythms: dict[str, Counter] = {}
    eco: dict[str, Counter] = {}
    openings: dict[str, Counter] = {}
    finals: dict[str, Counter] = {}
    elo_history = []
    problems = []
    for game in games:
        outcome = game["resultado"]
        outcomes[outcome] += 1
        colors[game["color"]][outcome] += 1
        rhythm = game.get("ritmo", "sin_tiempo")
        rhythms.setdefault(rhythm, Counter())[outcome] += 1
        eco_code = game.get("eco")
        if eco_code:
            eco.setdefault(eco_code, Counter())[outcome] += 1
        opening = game.get("opening") or game.get("apertura") or "Sin clasificar"
        openings.setdefault(opening, Counter())[outcome] += 1
        category = game.get("entrada_final", {}).get(
            "categoria", "sin_final_detectado"
        )
        finals.setdefault(category, Counter())[outcome] += 1
        game_date = game.get("fecha_local") or game.get("fecha_argentina")
        elo = _valid_elo(game.get("elo_jugador"))
        if game_date and elo is not None:
            try:
                datetime.fromisoformat(game_date)
            except (TypeError, ValueError):
                pass
            else:
                elo_history.append({
                    "fecha": game_date,
                    "elo": elo,
                    "resultado": outcome,
                    "ritmo": rhythm,
                })
        problems.extend(game.get("posiciones_problema", []))

    def category_rows(source: dict[str, Counter]) -> dict[str, dict[str, Any]]:
        rows = {}
        for name, counts in source.items():
            rows[name] = {
                "partidas": sum(counts.values()),
                "victorias": counts["victoria"],
                "derrotas": counts["derrota"],
                "tablas": counts["tabla"],
            }
        return add_percentages(rows)

    eco_rows = []
    for code, counts in category_rows(eco).items():
        eco_rows.append({"codigo": code, **counts})
    eco_rows.sort(key=lambda item: item["partidas"], reverse=True)
    opening_rows = []
    for name, counts in category_rows(openings).items():
        opening_rows.append({"nombre": name, **counts})
    opening_rows.sort(key=lambda item: item["partidas"], reverse=True)
    final_rows = []
    for category, counts in category_rows(finals).items():
        final_rows.append({"categoria": category, **counts})
    final_rows.sort(key=lambda item: item["partidas"], reverse=True)

    wins = outcomes["victoria"]
    losses = outcomes["derrota"]
    draws = outcomes["tabla"]
    total = wins + losses + draws
    merged = {
        "usuario": reports[0].get("usuario", "Jugador"),
        "zona_horaria": reports[0].get("zona_horaria", "UTC"),
        "plataforma_principal": "multi_fuente",
        "partidas_totales": total,
        "victorias": wins,
        "derrotas": losses,
        "tablas": draws,
        "efectividad_pct": round((wins + 0.5 * draws) / total * 100, 2)
        if total else 0,
        "por_color": category_rows(colors),
        "por_ritmo": category_rows(rhythms),
        "evolucion_elo": sorted(elo_history, key=lambda item: item["fecha"]),
        "rendimiento_eco": eco_rows,
        "rendimiento_opening": opening_rows,
        "finales": final_rows,
        "posiciones_problema": problems,
        "duplicadas_omitidas": deduplicated["duplicadas_omitidas"],
        "fuentes": [
            report.get("plataforma_principal")
            for report in reports
            if report.get("plataforma_principal")
        ],
        "partidas": games,
    }
    merged["snapshot"] = snapshot(merged)
    return merged
