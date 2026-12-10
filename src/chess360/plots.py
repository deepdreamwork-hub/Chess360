"""Graficos de resumen del informe Chess360."""

from __future__ import annotations

from pathlib import Path
from textwrap import shorten
from typing import Any

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import numpy as np


_RESULT_COLORS = {
    "victorias": "#2e8b57",
    "derrotas": "#c94c4c",
    "tablas": "#d6a532",
}


def _draw_outcomes(axis: Any, report: dict[str, Any]) -> None:
    labels = ["Victorias", "Derrotas", "Tablas"]
    keys = ["victorias", "derrotas", "tablas"]
    values = [report.get(key, 0) for key in keys]
    colors = [_RESULT_COLORS[key] for key in keys]
    bars = axis.bar(labels, values, color=colors)
    axis.set_title("Resultados generales")
    axis.set_ylabel("Partidas")
    axis.grid(axis="y", alpha=0.25)
    axis.bar_label(bars, padding=3)


def _draw_categories(axis: Any, report: dict[str, Any]) -> None:
    categories = []
    for label, collection in (
        ("Blancas", report.get("por_color", {})),
        ("Negras", report.get("por_color", {})),
        *[(name, report.get("por_ritmo", {})) for name in report.get("por_ritmo", {})],
    ):
        data = collection.get(label, {})
        if data.get("partidas", 0):
            categories.append((label, data))

    x = np.arange(len(categories))
    width = 0.24
    for index, result in enumerate(("victorias", "derrotas", "tablas")):
        values = [data.get(f"{result}_pct", 0) for _, data in categories]
        axis.bar(
            x + (index - 1) * width,
            values,
            width,
            label=result.capitalize(),
            color=_RESULT_COLORS[result],
        )
    axis.set_xticks(x, [label for label, _ in categories], rotation=25, ha="right")
    axis.set_ylim(0, 100)
    axis.set_ylabel("Porcentaje de partidas")
    axis.set_title("Resultados por color y ritmo")
    axis.legend(fontsize=8)
    axis.grid(axis="y", alpha=0.25)


def _draw_elo(axis: Any, report: dict[str, Any]) -> None:
    history = [
        item for item in report.get("evolucion_elo", [])
        if item.get("fecha") and item.get("elo") is not None
    ]
    history.sort(key=lambda item: item["fecha"])
    if not history:
        axis.text(0.5, 0.5, "Sin datos de Elo", ha="center", va="center")
        axis.set_axis_off()
        return
    dates = [item["fecha"][:10] for item in history]
    ratings = [item["elo"] for item in history]
    axis.plot(dates, ratings, color="#3569a8", linewidth=1.2, alpha=0.75)
    axis.scatter(dates, ratings, color="#3569a8", s=8, alpha=0.45)
    axis.set_title("Evolución del Elo registrado")
    axis.set_ylabel("Elo")
    axis.tick_params(axis="x", labelrotation=25)
    axis.grid(alpha=0.25)


def _draw_openings(axis: Any, report: dict[str, Any]) -> None:
    openings = sorted(
        report.get("rendimiento_opening", []),
        key=lambda item: item.get("partidas", 0),
        reverse=True,
    )[:10]
    if not openings:
        axis.text(0.5, 0.5, "Sin aperturas", ha="center", va="center")
        axis.set_axis_off()
        return
    labels = [shorten(item["nombre"], width=32, placeholder="...") for item in openings]
    rates = [item.get("victorias_pct", 0) for item in openings]
    bars = axis.barh(labels[::-1], rates[::-1], color="#668fbd")
    axis.set_xlim(0, 100)
    axis.set_xlabel("Porcentaje de victorias")
    axis.set_title("Top 10 aperturas por volumen")
    axis.grid(axis="x", alpha=0.25)
    for bar, item in zip(bars, openings[::-1]):
        width = bar.get_width()
        inside = width >= 84
        axis.text(
            width - 1 if inside else width + 1,
            bar.get_y() + bar.get_height() / 2,
            f"{item.get('partidas', 0)} partidas",
            va="center",
            ha="right" if inside else "left",
            color="white" if inside else "black",
            fontsize=8,
        )


def _draw_heatmap(axis: Any, report: dict[str, Any]) -> None:
    day_names = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"]
    time_names = [
        "Madrugada (00-05h)",
        "Mañana (06-11h)",
        "Tarde (12-17h)",
        "Noche (18-23h)",
    ]
    heatmap = report.get("mapa_calor", {})
    values = np.full((len(day_names), len(time_names)), np.nan)
    for day_index, day in enumerate(day_names):
        for time_index, time_name in enumerate(time_names):
            data = heatmap.get(day, {}).get(time_name)
            if data and data.get("partidas", 0):
                games = data["partidas"]
                points = data.get("victorias", 0) + 0.5 * data.get("tablas", 0)
                values[day_index, time_index] = points / games * 100
    if np.isnan(values).all():
        axis.text(0.5, 0.5, "Sin datos horarios", ha="center", va="center")
        axis.set_axis_off()
        return
    image = axis.imshow(values, cmap="RdYlGn", vmin=0, vmax=100, aspect="auto")
    axis.set_xticks(range(len(time_names)), ["Madrugada", "Mañana", "Tarde", "Noche"])
    axis.set_yticks(range(len(day_names)), day_names)
    axis.set_title("Efectividad por día y franja")
    for y in range(values.shape[0]):
        for x in range(values.shape[1]):
            if not np.isnan(values[y, x]):
                axis.text(x, y, f"{values[y, x]:.0f}%", ha="center", va="center")
    axis.figure.colorbar(image, ax=axis, label="Efectividad (%)", fraction=0.046)


def _draw_phase_time(axis: Any, report: dict[str, Any]) -> None:
    averages: dict[str, list[float]] = {"apertura": [], "medio": [], "final": []}
    for game in report.get("partidas", []):
        for phase, data in game.get("patrones", {}).get("tiempo_por_fase", {}).items():
            average = data.get("promedio_seg")
            if average is not None:
                averages.setdefault(phase, []).append(average)
    phases = [phase for phase in ("apertura", "medio", "final") if averages.get(phase)]
    if not phases:
        axis.text(0.5, 0.5, "Sin relojes por fase", ha="center", va="center")
        axis.set_axis_off()
        return
    means = [float(np.mean(averages[phase])) for phase in phases]
    bars = axis.bar(phases, means, color="#8b75a8")
    axis.bar_label(bars, fmt="%.1fs", padding=3)
    axis.set_ylabel("Segundos promedio por movimiento")
    axis.set_title("Tiempo consumido por fase")
    axis.grid(axis="y", alpha=0.25)


def generate_dashboard(report: dict[str, Any], path: str | Path) -> Path:
    """Genera y guarda un panel PNG; no abre una ventana gráfica."""
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    figure, axes = plt.subplots(3, 2, figsize=(15, 16))
    figure.suptitle(
        f"Chess360 — {report.get('usuario', 'Jugador')} "
        f"({report.get('partidas_totales', 0)} partidas)",
        fontsize=16,
        fontweight="bold",
    )
    _draw_outcomes(axes[0, 0], report)
    _draw_categories(axes[0, 1], report)
    _draw_elo(axes[1, 0], report)
    _draw_openings(axes[1, 1], report)
    _draw_heatmap(axes[2, 0], report)
    _draw_phase_time(axes[2, 1], report)
    figure.tight_layout(rect=(0, 0, 1, 0.97))
    figure.savefig(destination, dpi=160, bbox_inches="tight")
    plt.close(figure)
    return destination
