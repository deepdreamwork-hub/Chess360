"""Snapshots, deduplicacion y comparacion de historiales."""

from __future__ import annotations

import re
from collections import Counter
from datetime import date, datetime
from hashlib import sha256
from math import isfinite
from typing import Any
from urllib.parse import urlparse

from .metrics import (
    add_percentages,
    calculate_tilt,
    chronological_games,
    endgame_conversion,
    endgame_result_rates,
    moving_effectiveness,
)
from .openings import repertoire_deviation
from .study import recommend_study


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
OUTCOME_FIELDS = {
    "victoria": "victorias",
    "derrota": "derrotas",
    "tabla": "tablas",
}


def _valid_elo(value: Any) -> float | None:
    if value is None:
        return None
    try:
        elo = float(value.strip() if isinstance(value, str) else value)
    except (TypeError, ValueError):
        return None
    return elo if isfinite(elo) and elo > 0 else None


def _normalized_header(value: Any) -> str:
    if value is None:
        return ""
    normalized = " ".join(str(value).split()).casefold()
    return (
        ""
        if normalized in {"", "?", "??", "????", "??:??:??", "*"}
        else normalized
    )


def _normalized_date(headers: Any) -> str:
    for key in ("UTCDate", "Date"):
        value = _normalized_header(headers.get(key)).replace("-", ".")
        if any(character.isdigit() for character in value):
            return value
    return ""


def _normalized_time(headers: Any) -> str:
    for key in ("UTCTime", "EndTime"):
        value = headers.get(key)
        if value is None:
            continue
        match = re.match(
            r"^\s*(\d{1,2}):(\d{2}):(\d{2})(?:\s|$)",
            str(value),
        )
        if not match:
            continue
        hour, minute, second = (int(part) for part in match.groups())
        if hour > 23 or minute > 59 or second > 59:
            continue
        return f"{hour:02d}:{minute:02d}:{second:02d}"
    return ""


def game_fingerprint(game: Any) -> str:
    headers = game.headers
    moves = [
        node.move.uci()
        for node in game.mainline()
        if node.move is not None
    ]
    exact_time = _normalized_time(headers)
    fen = " ".join((headers.get("FEN") or "").split())
    identity_parts = [
        _normalized_header(headers.get("White")),
        _normalized_header(headers.get("Black")),
        _normalized_header(headers.get("Result")),
        _normalized_date(headers),
        exact_time,
        fen,
        " ".join(moves),
    ]
    if not exact_time:
        identity_parts.append(_normalized_header(headers.get("Round")))
    identity = "|".join(identity_parts)
    return sha256(identity.encode("utf-8")).hexdigest()


def extract_platform_game_id(game: Any) -> tuple[str | None, str | None]:
    """Extrae identificadores directos y confiables de partidas online."""
    headers = game.headers
    lichess_id = (headers.get("GameId") or "").strip()
    if re.fullmatch(r"[A-Za-z0-9]{8,12}", lichess_id):
        return "lichess", lichess_id

    for key in ("Link", "Site"):
        url = (headers.get(key) or "").strip()
        if not url:
            continue
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower()
        path = parsed.path.strip("/")

        if host == "lichess.org" or host.endswith(".lichess.org"):
            segments = path.split("/")
            if any(
                segment.lower() in {"study", "broadcast", "training"}
                for segment in segments
            ):
                continue
            if (
                segments
                and re.fullmatch(r"[A-Za-z0-9]{8,12}", segments[0])
                and len(segments) <= 2
                and (len(segments) == 1 or segments[1].lower() in {"white", "black"})
            ):
                return "lichess", segments[0]

        if host == "chess.com" or host.endswith(".chess.com"):
            match = re.search(
                r"(?:^|/)(?:game/(?:live|daily)|(?:live|daily)/game)/(\d+)(?:/|$)",
                path,
                re.IGNORECASE,
            )
            if match:
                return "chess.com", match.group(1)

    return None, None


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
    source_report = reports[0] if reports else {}
    outcomes: Counter[str] = Counter()
    colors: dict[str, Counter] = {
        "Blancas": Counter(),
        "Negras": Counter(),
    }
    rhythms: dict[str, Counter] = {rhythm: Counter() for rhythm in RITMOS}
    eco: dict[str, Counter] = {}
    openings: dict[str, Counter] = {}
    finals: dict[str, Counter] = {}
    elo_history = []
    elo_by_rhythm: dict[str, list[dict[str, Any]]] = {}
    heatmap: dict[str, dict[str, dict[str, int]]] = {}
    day_counts = {
        day: {"partidas": 0, "victorias": 0, "derrotas": 0, "tablas": 0}
        for day in DAYS + ["Sin fecha"]
    }
    period_counts = {
        period: {"partidas": 0, "victorias": 0, "derrotas": 0, "tablas": 0}
        for period in FRANJAS
    }
    repertoire_data: dict[str, dict[str, Any]] = {}
    problems: list[dict[str, Any]] = []
    breakpoints: list[dict[str, Any]] = []
    captures = checks = promotions = castled = 0
    time_by_rhythm: dict[str, dict[str, list[float]]] = {}

    def record_result(bucket: dict[str, int], outcome: str | None) -> None:
        bucket["partidas"] += 1
        outcome_field = OUTCOME_FIELDS.get(outcome or "")
        if outcome_field:
            bucket[outcome_field] += 1

    for game in games:
        outcome = game.get("resultado")
        if outcome in OUTCOME_FIELDS:
            outcomes[outcome] += 1
        color = game.get("color")
        if color in colors and outcome in OUTCOME_FIELDS:
            colors[color][outcome] += 1
        rhythm = game.get("ritmo") or "sin_tiempo"
        rhythms.setdefault(rhythm, Counter())[outcome or "sin_resultado"] += 1
        eco_code = game.get("eco")
        if eco_code:
            eco.setdefault(eco_code, Counter())[outcome or "sin_resultado"] += 1
        opening = game.get("opening") or game.get("apertura") or "Sin clasificar"
        openings.setdefault(opening, Counter())[outcome or "sin_resultado"] += 1
        category = (game.get("entrada_final") or {}).get(
            "categoria", "sin_final_detectado"
        )
        finals.setdefault(category, Counter())[outcome or "sin_resultado"] += 1

        game_date = game.get("fecha_local") or game.get("fecha_argentina")
        date_value = None
        if game_date:
            try:
                date_value = datetime.fromisoformat(game_date)
            except (TypeError, ValueError):
                pass
        period = game.get("franja_horaria") or "Sin hora"
        day = (
            DAYS[date_value.weekday()]
            if date_value is not None and period != "Sin hora"
            else "Sin fecha"
        )
        record_result(day_counts.setdefault(
            day, {"partidas": 0, "victorias": 0, "derrotas": 0, "tablas": 0}
        ), outcome)
        record_result(period_counts.setdefault(
            period,
            {"partidas": 0, "victorias": 0, "derrotas": 0, "tablas": 0},
        ), outcome)
        heat_bucket = heatmap.setdefault(day, {}).setdefault(
            period,
            {"partidas": 0, "victorias": 0, "derrotas": 0, "tablas": 0},
        )
        record_result(heat_bucket, outcome)

        elo = _valid_elo(game.get("elo_jugador"))
        if date_value is not None and elo is not None:
            elo_history.append({
                "fecha": game_date,
                "elo": elo,
                "resultado": outcome,
                "ritmo": rhythm,
            })
            elo_by_rhythm.setdefault(rhythm, []).append({
                "fecha": game_date,
                "elo": elo,
                "resultado": outcome,
            })

        opening_data = repertoire_data.setdefault(
            opening,
            {"partidas": 0, "desviaciones": Counter(), "ultima_teorica": Counter()},
        )
        opening_data["partidas"] += 1
        deviation = repertoire_deviation(
            game.get("eco") or "",
            game.get("movimientos_san") or [],
        )
        if deviation["desviacion"]:
            opening_data["desviaciones"][deviation["desviacion"]] += 1
        if deviation["ultima_jugada_teorica"]:
            opening_data["ultima_teorica"][
                deviation["ultima_jugada_teorica"]
            ] += 1

        problems.extend(game.get("posiciones_problema") or [])
        motor = game.get("motor") or {}
        breakpoints.extend(motor.get("puntos_quiebre") or [])
        for field in ("capturas", "jaques", "coronaciones"):
            value = game.get(field, 0)
            if isinstance(value, (int, float)):
                if field == "capturas":
                    captures += value
                elif field == "jaques":
                    checks += value
                else:
                    promotions += value
        castled += bool(
            ((game.get("patrones") or {}).get("enroque") or {}).get("ply")
        )
        for phase, details in (
            (game.get("patrones") or {}).get("tiempo_por_fase", {}) or {}
        ).items():
            average = details.get("promedio_seg")
            if average is not None:
                time_by_rhythm.setdefault(rhythm, {}).setdefault(
                    phase, []
                ).append(average)

    def category_rows(source: dict[str, Counter]) -> dict[str, dict[str, Any]]:
        rows = {}
        for name, counts in source.items():
            wins = counts["victoria"]
            losses = counts["derrota"]
            draws = counts["tabla"]
            rows[name] = {
                "partidas": wins + losses + draws,
                "victorias": wins,
                "derrotas": losses,
                "tablas": draws,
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
        final_rows.append({
            "categoria": category,
            **counts,
            **endgame_result_rates(
                counts["victorias"], counts["derrotas"], counts["tablas"]
            ),
        })
    final_rows.sort(key=lambda item: item["partidas"], reverse=True)

    repertoire = [
        {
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
        }
        for name, data in repertoire_data.items()
    ]
    repertoire.sort(key=lambda item: item["partidas"], reverse=True)

    elo_by_rhythm_report = {}
    for rhythm, history in elo_by_rhythm.items():
        history.sort(key=lambda item: item["fecha"])
        ratings = [item["elo"] for item in history]
        elo_by_rhythm_report[rhythm] = {
            "partidas": len(history),
            "elo_inicial": ratings[0] if ratings else None,
            "elo_final": ratings[-1] if ratings else None,
            "variacion": ratings[-1] - ratings[0] if len(ratings) >= 2 else 0,
            "historial": history,
        }

    time_by_rhythm_report = {
        rhythm: {
            phase: {
                "promedio_seg": round(sum(values) / len(values), 2),
                "movimientos": len(values),
            }
            for phase, values in phases.items()
        }
        for rhythm, phases in time_by_rhythm.items()
    }

    wins = outcomes["victoria"]
    losses = outcomes["derrota"]
    draws = outcomes["tabla"]
    total = len(games)
    preferred_rhythm = max(
        rhythms,
        key=lambda name: rhythms[name]["victoria"] + rhythms[name]["derrota"]
        + rhythms[name]["tabla"],
        default="sin_tiempo",
    )
    preferred_share = (
        (rhythms[preferred_rhythm]["victoria"]
         + rhythms[preferred_rhythm]["derrota"]
         + rhythms[preferred_rhythm]["tabla"]) / total * 100
        if total else 0.0
    )
    final_conversion, finals_detected = endgame_conversion(games)
    criteria = source_report.get("criterio_tilt") or {}
    tilt_window = criteria.get("ventana_minutos", 3)
    tilt_streak = criteria.get("racha_derrotas", 2)
    streak = moving_effectiveness(
        (game.get("resultado") for game in chronological_games(games)),
    )
    incidents = [
        incident
        for report in reports
        for incident in report.get("incidencias", []) or []
    ]
    profile_style = {
        "capturas_por_partida": round(captures / total, 2) if total else 0.0,
        "jaques_por_partida": round(checks / total, 2) if total else 0.0,
        "solidez_enroque_pct": round(castled / total * 100, 2) if total else 0.0,
        "ritmo_preferido": preferred_rhythm,
        "preferencia_ritmo_pct": round(preferred_share, 2),
        "conversion_final_pct": final_conversion,
        "finales_detectados": finals_detected,
        "efectividad_pct": round(
            (wins + 0.5 * draws) / total * 100, 2
        ) if total else 0.0,
    }
    merged = {
        "usuario": source_report.get("usuario", "Jugador"),
        "zona_horaria": source_report.get("zona_horaria", "UTC"),
        "plataforma_principal": "multi_fuente",
        "partidas_totales": total,
        "victorias": wins,
        "derrotas": losses,
        "tablas": draws,
        "victorias_pct": round(wins / total * 100, 2) if total else 0.0,
        "efectividad_pct": round((wins + 0.5 * draws) / total * 100, 2)
        if total else 0.0,
        "por_color": category_rows(colors),
        "por_ritmo": category_rows(rhythms),
        "evolucion_elo": sorted(elo_history, key=lambda item: item["fecha"]),
        "rendimiento_eco": eco_rows,
        "rendimiento_opening": opening_rows,
        "finales": final_rows,
        "repertorio": repertoire,
        "mapa_calor": heatmap,
        "por_dia": day_counts,
        "por_franja": period_counts,
        "elo_por_ritmo": elo_by_rhythm_report,
        "tilt": calculate_tilt(games, tilt_window, tilt_streak),
        "criterio_tilt": {
            "ventana_minutos": tilt_window,
            "racha_derrotas": tilt_streak,
        },
        "puntos_quiebre_motor": breakpoints,
        "posiciones_problema": problems,
        "perfil_estilo": profile_style,
        "efectividad_blancas_pct": round(
            (colors["Blancas"]["victoria"] + 0.5 * colors["Blancas"]["tabla"])
            / max(1, sum(colors["Blancas"].values())) * 100, 2
        ),
        "efectividad_negras_pct": round(
            (colors["Negras"]["victoria"] + 0.5 * colors["Negras"]["tabla"])
            / max(1, sum(colors["Negras"].values())) * 100, 2
        ),
        "tiempo_por_ritmo": time_by_rhythm_report,
        "tacticas": {
            "capturas": captures,
            "jaques": checks,
            "coronaciones": promotions,
            "capturas_por_partida": captures / total if total else 0.0,
            "jaques_por_partida": checks / total if total else 0.0,
            "coronaciones_por_partida": promotions / total if total else 0.0,
        },
        "incidencias": incidents,
        "plan_estudio": recommend_study({"posiciones_problema": problems}),
        **streak,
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
