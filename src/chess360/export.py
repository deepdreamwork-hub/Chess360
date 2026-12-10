"""Exportacion de datos analiticos."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

from .study import study_pgn


def export_json(report: dict[str, Any], path: str | Path) -> Path:
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        json.dumps(report, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return destination


def export_summary_csv(report: dict[str, Any], path: str | Path) -> Path:
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(["metrica", "valor"])
        for key in (
            "usuario", "plataforma_principal", "zona_horaria", "partidas_totales",
            "victorias", "derrotas", "tablas", "efectividad_pct",
            "efectividad_blancas_pct", "efectividad_negras_pct",
            "racha_actual", "racha_max_victorias", "racha_max_derrotas",
            "correlacion_elo_duracion",
        ):
            writer.writerow([key, report.get(key)])
    return destination


def export_eco_csv(report: dict[str, Any], path: str | Path) -> Path:
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(["codigo_eco", "partidas"])
        for item in report.get("eco", []):
            writer.writerow([item["codigo"], item["partidas"]])
    return destination


def export_openings_csv(report: dict[str, Any], path: str | Path) -> Path:
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow([
            "tipo", "nombre", "partidas", "victorias_pct",
            "derrotas_pct", "tablas_pct",
        ])
        for item in report.get("rendimiento_eco", []):
            writer.writerow([
                "ECO", item["codigo"], item["partidas"],
                item["victorias_pct"], item["derrotas_pct"], item["tablas_pct"],
            ])
        for item in report.get("rendimiento_opening", []):
            writer.writerow([
                "Opening", item["nombre"], item["partidas"],
                item["victorias_pct"], item["derrotas_pct"], item["tablas_pct"],
            ])
    return destination


def export_repertoire_csv(report: dict[str, Any], path: str | Path) -> Path:
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow([
            "apertura", "partidas", "ultima_jugada_teorica",
            "desviacion_mas_frecuente",
        ])
        for item in report.get("repertorio", []):
            writer.writerow([
                item["nombre"],
                item["partidas"],
                item["ultimas_jugadas_teoricas"][0]["jugada"]
                if item["ultimas_jugadas_teoricas"] else "",
                item["desviaciones"][0]["jugada"]
                if item["desviaciones"] else "",
            ])
    return destination


def export_endgames_csv(report: dict[str, Any], path: str | Path) -> Path:
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow([
            "categoria", "partidas", "victorias_pct", "derrotas_pct",
            "tablas_pct", "conversion_pct", "salvacion_pct",
        ])
        for item in report.get("finales", []):
            writer.writerow([
                item["categoria"], item["partidas"], item["victorias_pct"],
                item["derrotas_pct"], item["tablas_pct"],
                item["conversion_pct"], item["salvacion_pct"],
            ])
    return destination


def export_problem_positions_csv(report: dict[str, Any], path: str | Path) -> Path:
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow([
            "partida", "tipo", "ply", "fase", "perdida_peones", "fen",
        ])
        for item in report.get("posiciones_problema", []):
            writer.writerow([
                item["partida"], item["tipo"], item["ply"], item["fase"],
                item.get("perdida_peones"), item["fen"],
            ])
    return destination


def export_study_plan_csv(report: dict[str, Any], path: str | Path) -> Path:
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow([
            "prioridad", "tipo", "fase", "frecuencia",
            "perdida_promedio_peones", "titulo", "objetivo",
            "ejercicio", "duracion_min",
        ])
        for item in report.get("plan_estudio", {}).get("plan", []):
            writer.writerow([
                item["prioridad"], item["tipo"], item["fase"],
                item["frecuencia"], item.get("perdida_promedio_peones"),
                item["titulo"], item["objetivo"], item["ejercicio"],
                item["duracion_min"],
            ])
    return destination


def export_study_pgn(report: dict[str, Any], path: str | Path) -> Path:
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        study_pgn(report.get("posiciones_problema", [])),
        encoding="utf-8",
    )
    return destination
