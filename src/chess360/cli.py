"""Interfaz de linea de comandos."""

from __future__ import annotations

import argparse
import sqlite3
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .analysis import analyze_pgn
from .downloader import download_history, fetch_player_stats
from .engine import find_stockfish
from .plots import generate_dashboard
from .storage import (
    backup_database,
    ensure_player_account,
    get_database_path,
    import_pgn_file,
    list_accounts,
    list_games,
    restore_database,
)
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
    parser.add_argument(
        "--plataforma",
        choices=["lichess", "lichess.com", "chess.com", "local"],
        help="Plataforma para seleccionar una cuenta de la biblioteca local",
    )
    parser.add_argument(
        "--db",
        help="Ruta de la base SQLite (por defecto CHESS360_DB_PATH o data/chess360.db)",
    )
    parser.add_argument(
        "--sin-guardar",
        action="store_true",
        help="Analizar sin importar las partidas a la biblioteca local",
    )
    parser.add_argument(
        "--desde-biblioteca",
        action="store_true",
        help="Analizar partidas ya guardadas, sin descargar ni reimportar",
    )
    backup_group = parser.add_mutually_exclusive_group()
    backup_group.add_argument("--backup", metavar="RUTA")
    backup_group.add_argument("--restaurar", metavar="RUTA")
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


def _canonical_platform(platform: str | None) -> str | None:
    if platform is None:
        return None
    normalized = platform.strip().casefold()
    return "lichess" if normalized == "lichess.com" else normalized


def _write_library_pgn(db_path: Path, account_id: int) -> Path:
    games = list_games(db_path, account_id=account_id)
    if not games:
        raise ValueError("La cuenta seleccionada no tiene partidas guardadas.")
    handle = tempfile.NamedTemporaryFile(
        mode="w",
        encoding="utf-8",
        suffix=".pgn",
        delete=False,
    )
    path = Path(handle.name)
    try:
        with handle:
            handle.write("\n\n".join(game["pgn_text"] for game in games))
        return path
    except Exception:
        path.unlink(missing_ok=True)
        raise


def main() -> int:
    args = build_parser().parse_args()
    db_path = get_database_path(args.db)
    if args.backup or args.restaurar:
        try:
            if args.backup:
                backup_database(db_path, args.backup)
                print(f"Respaldo creado: {args.backup}")
            else:
                restore_database(args.restaurar, db_path)
                print(f"Biblioteca restaurada desde: {args.restaurar}")
        except (OSError, sqlite3.Error, ValueError) as exc:
            print(f"Error de respaldo/restauración: {exc}")
            return 1
        return 0

    library_account = None
    library_temp_path = None
    if args.desde_biblioteca:
        if not args.usuario:
            print("--desde-biblioteca requiere --usuario.")
            return 1
        if args.pgn or args.sitio:
            print("--desde-biblioteca no se combina con un PGN ni con --sitio.")
            return 1
        requested_platform = _canonical_platform(args.plataforma)
        matches = [
            account for account in list_accounts(db_path)
            if account["username"].casefold() == args.usuario.strip().casefold()
            and (
                requested_platform is None
                or account["platform"] == requested_platform
            )
        ]
        if not matches:
            print(
                f"No se encontró la cuenta '{args.usuario}' "
                "en la biblioteca local."
            )
            return 1
        if len(matches) > 1:
            platforms = ", ".join(sorted(account["platform"] for account in matches))
            print(
                f"Hay varias cuentas llamadas '{args.usuario}' "
                f"({platforms}); indica --plataforma."
            )
            return 1
        library_account = matches[0]
        try:
            library_temp_path = _write_library_pgn(
                db_path, library_account["id"]
            )
        except (OSError, sqlite3.Error, ValueError) as exc:
            print(f"Error al leer la biblioteca: {exc}")
            return 1
        pgn_path = str(library_temp_path)
        username = library_account["username"]
    elif args.pgn:
        pgn_path = args.pgn
        username = args.usuario or Path(pgn_path).stem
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
        username = args.usuario
    else:
        print("Indica un archivo PGN o combina --usuario con --sitio.")
        return 1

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
    finally:
        if library_temp_path is not None:
            library_temp_path.unlink(missing_ok=True)
    if "error" in report:
        print(report["error"])
        if report["incidencias"]:
            print("Incidencias:", *report["incidencias"], sep="\n- ")
        return 1

    if not args.desde_biblioteca and not args.sin_guardar:
        platform = _canonical_platform(
            args.sitio or report.get("plataforma_principal")
        ) or "local"
        try:
            ensure_player_account(db_path, platform, username)
            summary = import_pgn_file(
                db_path,
                pgn_path,
                platform=(
                    platform
                    if args.sitio or platform == "local"
                    else None
                ),
                source="download" if not args.pgn else "pgn_file",
            )
        except (OSError, sqlite3.Error, ValueError) as exc:
            print(f"Error de importación SQLite: {exc}")
            return 1
        print(
            "Importación SQLite: "
            f"{summary['imported']} nuevas / "
            f"{summary['duplicates']} duplicadas; "
            f"{summary['discarded']} descartadas."
        )

    if args.estadisticas_publicas and args.desde_biblioteca:
        print(
            "Aviso: se omiten estadísticas públicas al usar la biblioteca local "
            "para no acceder a la red."
        )
    elif args.estadisticas_publicas:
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
