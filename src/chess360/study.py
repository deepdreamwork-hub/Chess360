"""Recomendaciones de estudio basadas en errores reales del usuario."""

from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any


STUDY_GUIDES = {
    "blunder": {
        "titulo": "Evitar errores graves",
        "objetivo": "Reconocer tácticas, amenazas y cambios de material antes de jugar.",
        "ejercicio": "Reproduce cada posición sin motor; escribe la amenaza y calcula 3 jugadas.",
        "duracion_min": 20,
    },
    "mistake": {
        "titulo": "Reducir errores estratégicos",
        "objetivo": "Elegir planes consistentes y evitar pérdidas de ventaja.",
        "ejercicio": "Anota candidato, plan rival y evaluación antes de mover.",
        "duracion_min": 15,
    },
    "inaccuracy": {
        "titulo": "Afinar precisión",
        "objetivo": "Comparar la jugada elegida con la mejor alternativa.",
        "ejercicio": "Resuelve la posición dos veces: primero a ciegas y luego con análisis.",
        "duracion_min": 10,
    },
    "desviacion_apertura": {
        "titulo": "Reforzar el repertorio",
        "objetivo": "Memorizar la línea conocida y comprender por qué se desvía.",
        "ejercicio": "Repite la línea 5 veces y prepara una respuesta a la jugada rival.",
        "duracion_min": 15,
    },
    "presion_reloj": {
        "titulo": "Gestión de tiempo",
        "objetivo": "Evitar decisiones apresuradas con menos de 10 segundos.",
        "ejercicio": "Practica partidas rápidas usando un presupuesto por fase.",
        "duracion_min": 20,
    },
    "entrada_final_perdida": {
        "titulo": "Conversión y defensa de finales",
        "objetivo": "Reconocer el momento de transición y mejorar técnica de final.",
        "ejercicio": "Analiza la posición de entrada y compara tres planes de final.",
        "duracion_min": 25,
    },
}

PHASE_GUIDES = {
    "apertura": "Construye un repertorio corto y repasa planes, no solo movimientos.",
    "medio_juego": "Practica cálculo táctico, profilaxis y evaluación de planes.",
    "final": "Estudia conversión, activación del rey y estructura de peones.",
}

TYPE_PRIORITY = {
    "blunder": 100,
    "mistake": 80,
    "inaccuracy": 60,
    "presion_reloj": 75,
    "entrada_final_perdida": 70,
    "desviacion_apertura": 55,
}


def _phase_from_ply(ply: int | None) -> str:
    """Respaldo para problemas importados que no traen una fase calculada."""
    if ply is None:
        return "medio_juego"
    if ply <= 20:
        return "apertura"
    if ply <= 40:
        return "medio_juego"
    return "final"


def recommend_study(report: dict[str, Any], max_items: int = 12) -> dict[str, Any]:
    """Crea un plan de estudio ordenado por frecuencia e impacto."""
    problems = report.get("posiciones_problema", [])
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for problem in problems:
        kind = problem.get("tipo", "inaccuracy")
        phase = problem.get("fase") or _phase_from_ply(problem.get("ply"))
        grouped[(kind, phase)].append(problem)

    recommendations = []
    for (kind, phase), items in grouped.items():
        guide = STUDY_GUIDES.get(kind, STUDY_GUIDES["inaccuracy"])
        losses = [
            item.get("perdida_peones")
            for item in items
            if isinstance(item.get("perdida_peones"), (int, float))
        ]
        average_loss = round(sum(losses) / len(losses), 2) if losses else None
        frequency = len(items)
        priority = TYPE_PRIORITY.get(kind, 50) + min(20, frequency * 2)
        if average_loss is not None:
            priority += min(25, average_loss * 5)
        recommendations.append({
            "prioridad": round(priority, 1),
            "tipo": kind,
            "fase": phase,
            "frecuencia": frequency,
            "perdida_promedio_peones": average_loss,
            "titulo": guide["titulo"],
            "objetivo": guide["objetivo"],
            "ejercicio": guide["ejercicio"],
            "duracion_min": guide["duracion_min"],
            "indicacion_fase": PHASE_GUIDES[phase],
            "posiciones": items[:5],
        })

    recommendations.sort(
        key=lambda item: (-item["prioridad"], -item["frecuencia"], item["fase"])
    )
    selected = recommendations[:max_items]
    weekly_minutes = sum(item["duracion_min"] for item in selected)
    phase_counts = Counter(item["fase"] for item in selected)
    type_counts = Counter(item["tipo"] for item in selected)
    return {
        "resumen": {
            "posiciones_analizadas": len(problems),
            "temas_prioritarios": len(selected),
            "duracion_estimada_min": weekly_minutes,
            "fases": dict(phase_counts),
            "tipos": dict(type_counts),
        },
        "plan": selected,
    }


def study_pgn(problems: list[dict[str, Any]], max_positions: int = 20) -> str:
    """Exporta posiciones problema como PGN editable con FEN inicial."""
    blocks = []
    for index, problem in enumerate(problems[:max_positions], start=1):
        fen = problem.get("fen")
        if not fen:
            continue
        blocks.append(
            "\n".join([
                "[Event \"Chess360 estudio\"]",
                f'[Site "Posicion problema {index}"]',
                f'[Round "{problem.get("tipo", "error")}"]',
                f'[FEN "{fen}"]',
                '[SetUp "1"]',
                "[Result \"*\"]",
                "",
                "*",
            ])
        )
    return "\n\n".join(blocks) + ("\n" if blocks else "")
