"""Interfaz de linea de comandos."""

from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .analysis import analyze_pgn
from .downloader import download_history, fetch_player_stats
from .engine import find_stockfish
from .plots import generate_dashboard
from .export import (
    export_eco_csv,
    export_endgames_csv,
    export_json,
    export_openings_csv,
    export_problem_positions_csv,
    export_repertoire_csv,
    export_study_plan_csv,
    export_study_pgn,
    export_summary_csv,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Analisis de partidas PGN")
    parser.add_argument("pgn", nargs="?", help="Archivo PGN local (opcional)")
    parser.add_argument("--usuario", help="Usuario para descarga automatica")
    parser.add_argument("--sitio", choices=["lichess.com", "chess.com"])
    parser.add_argument("--desde", help="Fecha inicial ISO AAAA-MM-DD")
    parser.add_argument("--hasta", help="Fecha final ISO AAAA-MM-DD")
    parser.add_argument(
        "--zona-horaria",
        default="UTC",
        help="Zona horaria IANA para fechas locales (por defecto: UTC)",
    )
    parser.add_argument(
        "--estadisticas-publicas",
        action="store_true",
        help="Consultar perfil y estadísticas públicas de Chess.com o Lichess",
    )
    parser.add_argument("--salida", default="output", help="Directorio de salida")
    parser.add_argument("--plies-apertura", type=int, default=4)
    parser.add_argument("--ventana-movil", type=int, default=10)
    parser.add_argument(
        "--stockfish",
        nargs="?",
        const="auto",
        help="Usar Stockfish: ruta o 'auto' para detectar el ejecutable",
    )
    parser.add_argument("--engine-depth", type=int, default=12)
    parser.add_argument("--tilt-minutos", type=int, default=3)
    parser.add_argument("--tilt-racha", type=int, default=2)
    return parser


def main() -> int:
    args = build_parser().parse_args()
    if args.pgn:
        pgn_path = args.pgn
    elif args.usuario and args.sitio:
        until = datetime.now(timezone.utc)
        if args.hasta:
            until = (
                datetime.strptime(args.hasta, "%Y-%m-%d")
                + timedelta(days=1)
                - timedelta(microseconds=1)
            )
        if args.desde:
            since = datetime.strptime(args.desde, "%Y-%m-%d")
        else:
            since = until - timedelta(days=365)
        try:
            pgn_path = str(download_history(
                args.sitio,
                args.usuario,
                "data/pgn",
                since,
                until,
                args.zona_horaria,
            ))
            print(f"PGN descargado: {pgn_path}")
        except (ValueError, RuntimeError) as exc:
            print(f"Error de descarga: {exc}")
            return 1
    else:
        print("Indica un archivo PGN o combina --usuario con --sitio.")
        return 1

    username = args.usuario or Path(pgn_path).stem
    stockfish_path = None
    if args.stockfish == "auto":
        stockfish_path = find_stockfish()
    elif args.stockfish:
        stockfish_path = args.stockfish
    try:
        report = analyze_pgn(
            pgn_path,
            username,
            opening_plies=args.plies_apertura,
            moving_window=args.ventana_movil,
            stockfish_path=stockfish_path,
            engine_depth=args.engine_depth,
            tilt_window_minutes=args.tilt_minutos,
            tilt_streak=args.tilt_racha,
            timezone_name=args.zona_horaria,
        )
    except ValueError as exc:
        print(f"Error de análisis: {exc}")
        return 1
    if "error" in report:
        print(report["error"])
        if report["incidencias"]:
            print("Incidencias:", *report["incidencias"], sep="\n- ")
        return 1

    if args.estadisticas_publicas:
        profile_site = args.sitio or report.get("plataforma_principal")
        if profile_site not in {"chess.com", "lichess", "lichess.com"}:
            print(
                "Aviso: no se pudo identificar Chess.com o Lichess; "
                "se omiten las estadísticas públicas."
            )
        else:
            try:
                report["perfil_externo"] = fetch_player_stats(
                    profile_site, username
                )
            except (RuntimeError, ValueError) as exc:
                print(f"Aviso: no se pudo consultar el perfil externo: {exc}")

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    directory = Path(args.salida) / f"chess360_{stamp}"
    json_path = export_json(report, directory / "analisis.json")
    csv_path = export_summary_csv(report, directory / "resumen.csv")
    eco_csv_path = export_eco_csv(report, directory / "eco.csv")
    openings_csv_path = export_openings_csv(report, directory / "aperturas_rendimiento.csv")
    repertoire_csv_path = export_repertoire_csv(report, directory / "repertorio.csv")
    endgames_csv_path = export_endgames_csv(report, directory / "finales.csv")
    problems_csv_path = export_problem_positions_csv(
        report, directory / "posiciones_problema.csv"
    )
    study_csv_path = export_study_plan_csv(report, directory / "plan_estudio.csv")
    study_pgn_path = export_study_pgn(report, directory / "problemas_estudio.pgn")
    chart_path = generate_dashboard(report, directory / "dashboard_chess360.png")
    print(
        f"{report['usuario']}: {report['partidas_totales']} partidas | "
        f"{report['victorias']}V / {report['derrotas']}D / {report['tablas']}T | "
        f"Efectividad {report['efectividad_pct']:.1f}%"
    )
    print(f"Salida JSON: {json_path}")
    print(f"Salida CSV: {csv_path}")
    print(f"Salida ECO: {eco_csv_path}")
    print(f"Salida aperturas: {openings_csv_path}")
    print(f"Salida repertorio: {repertoire_csv_path}")
    print(f"Salida finales: {endgames_csv_path}")
    print(f"Salida posiciones problema: {problems_csv_path}")
    print(f"Salida plan de estudio: {study_csv_path}")
    print(f"Salida PGN de estudio: {study_pgn_path}")
    print(f"Gráficos: {chart_path}")
    if report["incidencias"]:
        print(f"Incidencias capturadas: {len(report['incidencias'])}")
    return 0
