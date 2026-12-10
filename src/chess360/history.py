"""Snapshots, deduplicacion y comparacion de historiales."""

from __future__ import annotations

from collections import Counter
from datetime import datetime
from hashlib import sha256
from typing import Any

from .metrics import add_percentages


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
        if game.get("fecha_argentina"):
            elo_history.append({
                "fecha": game["fecha_argentina"],
                "elo": game.get("elo_jugador"),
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
