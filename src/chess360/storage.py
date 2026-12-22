"""Persistencia local de partidas y cuentas de Chess360 en SQLite."""

from __future__ import annotations

import math
import os
import re
import sqlite3
import io
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

import chess
import chess.pgn

from .analysis import classify_time_control
from .history import extract_platform_game_id, game_fingerprint
from .metrics import game_quality
from .openings import name_from_eco
from .pgn_loader import iter_games


_SCHEMA_VERSION = 2
DEFAULT_DB_PATH = Path("data/chess360.db")
_V1_EXPECTED_TABLES = {
    "schema_migrations",
    "players",
    "player_accounts",
    "games",
}
_EXPECTED_TABLES = _V1_EXPECTED_TABLES | {
    "positions",
    "game_moves",
}


def get_database_path(db_path: str | Path | None = None) -> Path:
    """Resuelve la ruta explícita o la configuración local de Chess360."""
    if db_path is not None:
        return Path(db_path)
    return Path(os.environ.get("CHESS360_DB_PATH", DEFAULT_DB_PATH))


def _connect(db_path: str | Path) -> sqlite3.Connection:
    connection = sqlite3.connect(db_path)
    try:
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        if str(db_path) != ":memory:":
            connection.execute("PRAGMA journal_mode = WAL")
        return connection
    except Exception:
        connection.close()
        raise


def _now_utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _create_v1_schema(connection: sqlite3.Connection) -> None:
    statements = (
        """
        CREATE TABLE players (
            id INTEGER PRIMARY KEY,
            display_name TEXT NOT NULL,
            is_owner INTEGER NOT NULL DEFAULT 0 CHECK (is_owner IN (0, 1)),
            created_at TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE player_accounts (
            id INTEGER PRIMARY KEY,
            player_id INTEGER NOT NULL REFERENCES players(id) ON DELETE CASCADE,
            platform TEXT NOT NULL,
            username TEXT NOT NULL,
            username_norm TEXT NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE (platform, username_norm)
        )
        """,
        """
        CREATE TABLE games (
            id INTEGER PRIMARY KEY,
            fingerprint TEXT NOT NULL UNIQUE,
            platform TEXT,
            platform_game_id TEXT,
            source TEXT,
            pgn_text TEXT NOT NULL,
            white_name TEXT,
            black_name TEXT,
            white_account_id INTEGER REFERENCES player_accounts(id) ON DELETE SET NULL,
            black_account_id INTEGER REFERENCES player_accounts(id) ON DELETE SET NULL,
            white_elo REAL,
            black_elo REAL,
            result TEXT,
            time_control TEXT,
            rhythm TEXT,
            played_at_utc TEXT,
            pgn_date TEXT,
            eco TEXT,
            opening TEXT,
            initial_fen TEXT,
            imported_at TEXT NOT NULL
        )
        """,
        """
        CREATE UNIQUE INDEX games_platform_game_id_unique
        ON games(platform, platform_game_id)
        WHERE platform IS NOT NULL AND platform_game_id IS NOT NULL
        """,
        "CREATE INDEX games_played_at_utc_idx ON games(played_at_utc)",
        "CREATE INDEX games_white_account_id_idx ON games(white_account_id)",
        "CREATE INDEX games_black_account_id_idx ON games(black_account_id)",
        "CREATE INDEX games_rhythm_idx ON games(rhythm)",
        "CREATE INDEX games_eco_idx ON games(eco)",
    )
    for statement in statements:
        connection.execute(statement)


def _create_v2_schema(connection: sqlite3.Connection) -> None:
    statements = (
        """
        CREATE TABLE IF NOT EXISTS positions (
            id INTEGER PRIMARY KEY,
            position_key TEXT NOT NULL UNIQUE,
            turn TEXT NOT NULL CHECK (turn IN ('w', 'b'))
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS game_moves (
            id INTEGER PRIMARY KEY,
            game_id INTEGER NOT NULL REFERENCES games(id) ON DELETE CASCADE,
            ply INTEGER NOT NULL,
            move_uci TEXT NOT NULL,
            move_san TEXT NOT NULL,
            clock_sec REAL,
            position_before_id INTEGER NOT NULL REFERENCES positions(id),
            position_after_id INTEGER NOT NULL REFERENCES positions(id),
            UNIQUE (game_id, ply)
        )
        """,
        """
        CREATE INDEX IF NOT EXISTS game_moves_position_before_idx
        ON game_moves(position_before_id)
        """,
        """
        CREATE INDEX IF NOT EXISTS game_moves_position_move_idx
        ON game_moves(position_before_id, move_uci)
        """,
        """
        CREATE INDEX IF NOT EXISTS game_moves_position_after_idx
        ON game_moves(position_after_id)
        """,
        """
        CREATE INDEX IF NOT EXISTS game_moves_game_id_ply_idx
        ON game_moves(game_id, ply)
        """,
    )
    for statement in statements:
        connection.execute(statement)


def get_position_key(board: chess.Board) -> str:
    """Devuelve la clave de exploración con FEN y en passant legal."""
    return " ".join(board.fen(en_passant="legal").split()[:4])


def _position_id(
    connection: sqlite3.Connection,
    board: chess.Board,
    position_cache: dict[str, int],
) -> int:
    key = get_position_key(board)
    cached_id = position_cache.get(key)
    if cached_id is not None:
        return cached_id
    turn = "w" if board.turn == chess.WHITE else "b"
    connection.execute(
        "INSERT OR IGNORE INTO positions (position_key, turn) VALUES (?, ?)",
        (key, turn),
    )
    row = connection.execute(
        "SELECT id FROM positions WHERE position_key = ?", (key,)
    ).fetchone()
    if row is None:
        raise RuntimeError("No se pudo recuperar la posición recién indexada")
    position_id = int(row["id"])
    position_cache[key] = position_id
    return position_id


def _index_game_moves(
    connection: sqlite3.Connection,
    game_id: int,
    game: chess.pgn.Game,
    position_cache: dict[str, int],
) -> None:
    board = game.board()
    for ply, node in enumerate(game.mainline(), start=1):
        before_id = _position_id(connection, board, position_cache)
        move_san = board.san(node.move)
        move_uci = node.move.uci()
        clock_sec = node.clock()
        board.push(node.move)
        after_id = _position_id(connection, board, position_cache)
        connection.execute(
            """
            INSERT INTO game_moves (
                game_id, ply, move_uci, move_san, clock_sec,
                position_before_id, position_after_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                game_id,
                ply,
                move_uci,
                move_san,
                clock_sec,
                before_id,
                after_id,
            ),
        )


def _backfill_game_moves(
    connection: sqlite3.Connection,
    position_cache: dict[str, int],
) -> None:
    rows = connection.execute(
        """
        SELECT game.id, game.pgn_text
        FROM games AS game
        WHERE NOT EXISTS (
            SELECT 1 FROM game_moves AS move WHERE move.game_id = game.id
        )
        ORDER BY game.id
        """
    ).fetchall()
    for row in rows:
        game = chess.pgn.read_game(io.StringIO(row["pgn_text"]))
        if game is None:
            raise ValueError(
                f"La partida guardada {row['id']} no contiene un PGN válido"
            )
        _index_game_moves(
            connection, int(row["id"]), game, position_cache
        )


def initialize_database(db_path: str | Path) -> None:
    """Crea la base local y aplica las migraciones pendientes."""
    path = Path(db_path)
    if str(db_path) != ":memory:":
        path.parent.mkdir(parents=True, exist_ok=True)
    connection = _connect(db_path)
    try:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version INTEGER PRIMARY KEY,
                applied_at TEXT NOT NULL
            )
            """
        )
        row = connection.execute(
            "SELECT MAX(version) AS version FROM schema_migrations"
        ).fetchone()
        current_version = row["version"] or 0
        if current_version < 1:
            _create_v1_schema(connection)
            connection.execute(
                "INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)",
                (1, _now_utc()),
            )
            current_version = 1
        if current_version < 2:
            _create_v2_schema(connection)
            _backfill_game_moves(connection, {})
            connection.execute(
                "INSERT INTO schema_migrations (version, applied_at) "
                "VALUES (?, ?)",
                (_SCHEMA_VERSION, _now_utc()),
            )
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def get_schema_version(db_path: str | Path) -> int:
    """Devuelve la última versión aplicada, o cero si la base aún no tiene esquema."""
    connection = _connect(db_path)
    try:
        try:
            row = connection.execute(
                "SELECT MAX(version) AS version FROM schema_migrations"
            ).fetchone()
        except sqlite3.OperationalError as exc:
            if "no such table" in str(exc).lower():
                return 0
            raise
        return row["version"] or 0
    finally:
        connection.close()


def create_player(
    db_path: str | Path,
    display_name: str,
    *,
    is_owner: bool = False,
) -> int:
    initialize_database(db_path)
    name = display_name.strip()
    if not name:
        raise ValueError("El nombre visible del jugador no puede estar vacío")
    connection = _connect(db_path)
    try:
        cursor = connection.execute(
            "INSERT INTO players (display_name, is_owner, created_at) "
            "VALUES (?, ?, ?)",
            (name, int(is_owner), _now_utc()),
        )
        connection.commit()
        return int(cursor.lastrowid)
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def _normalize_name(value: str) -> str:
    return " ".join(value.split()).casefold()


def create_player_account(
    db_path: str | Path,
    player_id: int,
    platform: str,
    username: str,
) -> int:
    """Vincula explícitamente una cuenta de plataforma con un jugador."""
    initialize_database(db_path)
    platform_name = platform.strip().casefold()
    account_name = username.strip()
    normalized_name = _normalize_name(account_name)
    if not platform_name or not account_name:
        raise ValueError("La plataforma y el nombre de cuenta son obligatorios")
    connection = _connect(db_path)
    try:
        cursor = connection.execute(
            "INSERT INTO player_accounts "
            "(player_id, platform, username, username_norm, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (
                player_id,
                platform_name,
                account_name,
                normalized_name,
                _now_utc(),
            ),
        )
        connection.commit()
        return int(cursor.lastrowid)
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def ensure_player_account(
    db_path: str | Path,
    platform: str,
    username: str,
) -> int:
    """Crea o recupera la cuenta, manteniendo separadas las plataformas."""
    initialize_database(db_path)
    platform_name = platform.strip().casefold()
    account_name = username.strip()
    normalized_name = _normalize_name(account_name)
    if not platform_name or not account_name:
        raise ValueError("La plataforma y el nombre de cuenta son obligatorios")
    connection = _connect(db_path)
    try:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            "SELECT id FROM player_accounts "
            "WHERE platform = ? AND username_norm = ?",
            (platform_name, normalized_name),
        ).fetchone()
        if row is not None:
            connection.commit()
            return int(row["id"])
        cursor = connection.execute(
            "INSERT INTO players (display_name, is_owner, created_at) "
            "VALUES (?, 0, ?)",
            (account_name, _now_utc()),
        )
        player_id = int(cursor.lastrowid)
        cursor = connection.execute(
            """
            INSERT INTO player_accounts (
                player_id, platform, username, username_norm, created_at
            ) VALUES (?, ?, ?, ?, ?)
            """,
            (
                player_id,
                platform_name,
                account_name,
                normalized_name,
                _now_utc(),
            ),
        )
        connection.commit()
        return int(cursor.lastrowid)
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def _header_value(game: chess.pgn.Game, key: str) -> str | None:
    value = (game.headers.get(key) or "").strip()
    return None if value in {"", "?", "??", "????", "*"} else value


def _parse_pgn_date(value: str | None) -> str | None:
    if value is None:
        return None
    for date_format in ("%Y.%m.%d", "%Y-%m-%d"):
        try:
            return datetime.strptime(value, date_format).date().isoformat()
        except ValueError:
            continue
    return None


def _played_at_utc(game: chess.pgn.Game) -> str | None:
    date_text = _header_value(game, "UTCDate")
    time_text = _header_value(game, "UTCTime")
    parsed_date = _parse_pgn_date(date_text)
    if parsed_date is None or time_text is None:
        return None
    match = re.fullmatch(r"(\d{1,2}:\d{2}:\d{2})", time_text)
    if match is None:
        return None
    try:
        moment = datetime.fromisoformat(
            f"{parsed_date}T{match.group(1)}"
        ).replace(tzinfo=timezone.utc)
    except ValueError:
        return None
    return moment.isoformat(timespec="seconds")


def _parse_elo(value: str | None) -> int | float | None:
    if value is None:
        return None
    try:
        elo = float(value)
    except ValueError:
        return None
    if not math.isfinite(elo) or elo <= 0:
        return None
    return int(elo) if elo.is_integer() else elo


def _detect_platform(
    game: chess.pgn.Game,
    requested_platform: str | None,
    extracted_platform: str | None,
) -> str | None:
    if requested_platform:
        return requested_platform.strip().casefold()
    if extracted_platform:
        return extracted_platform
    for key in ("Site", "Link"):
        value = game.headers.get(key) or ""
        host = (urlparse(value).hostname or "").lower()
        if host == "lichess.org" or host.endswith(".lichess.org"):
            return "lichess"
        if host == "chess.com" or host.endswith(".chess.com"):
            return "chess.com"
    return None


def _find_account_id(
    connection: sqlite3.Connection,
    platform: str | None,
    username: str | None,
) -> int | None:
    if platform is None or username is None:
        return None
    row = connection.execute(
        "SELECT id FROM player_accounts "
        "WHERE platform = ? AND username_norm = ?",
        (platform, _normalize_name(username)),
    ).fetchone()
    return row["id"] if row is not None else None


def _pgn_text(game: chess.pgn.Game) -> str:
    for key, default in (
        ("Event", "?"),
        ("Site", "?"),
        ("Date", "????.??.??"),
        ("Round", "?"),
        ("White", "?"),
        ("Black", "?"),
        ("Result", "*"),
    ):
        if game.headers.get(key) == default:
            game.headers.pop(key, None)
    exporter = chess.pgn.StringExporter(
        headers=True,
        variations=True,
        comments=True,
        columns=None,
    )
    return game.accept(exporter)


def _coerce_board(position: chess.Board | str) -> chess.Board:
    if isinstance(position, chess.Board):
        return position
    if isinstance(position, str):
        return chess.Board(position)
    raise TypeError("La posición debe ser un tablero o una cadena FEN")


def get_available_moves(
    db_path: str | Path,
    position: chess.Board | str,
) -> list[dict]:
    """Lista jugadas principales observadas desde una posición."""
    initialize_database(db_path)
    board = _coerce_board(position)
    connection = _connect(db_path)
    try:
        row = connection.execute(
            "SELECT id FROM positions WHERE position_key = ?",
            (get_position_key(board),),
        ).fetchone()
        if row is None:
            return []
        moves = connection.execute(
            """
            SELECT move_uci, move_san, COUNT(DISTINCT game_id) AS game_count
            FROM game_moves
            WHERE position_before_id = ?
            GROUP BY move_uci, move_san
            ORDER BY game_count DESC, move_san, move_uci
            """,
            (row["id"],),
        ).fetchall()
        return [dict(move) for move in moves]
    finally:
        connection.close()


def list_games_by_position(
    db_path: str | Path,
    position: chess.Board | str,
) -> list[dict]:
    """Lista partidas cuya línea principal alcanzó la posición indicada."""
    initialize_database(db_path)
    board = _coerce_board(position)
    connection = _connect(db_path)
    try:
        rows = connection.execute(
            """
            SELECT DISTINCT game.*
            FROM games AS game
            JOIN game_moves AS move ON move.game_id = game.id
            JOIN positions AS position
                ON position.id = move.position_after_id
            WHERE position.position_key = ?
            ORDER BY game.played_at_utc IS NULL, game.played_at_utc, game.id
            """,
            (get_position_key(board),),
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        connection.close()


def import_pgn_file(
    db_path: str | Path,
    pgn_path: str | Path,
    *,
    platform: str | None = None,
    source: str | None = None,
) -> dict[str, int | list[str]]:
    """Importa partidas válidas del archivo, evitando repetir partidas guardadas."""
    initialize_database(db_path)
    summary: dict[str, int | list[str]] = {
        "imported": 0,
        "duplicates": 0,
        "discarded": 0,
        "incidents": 0,
        "incident_details": [],
    }
    details = summary["incident_details"]
    assert isinstance(details, list)
    connection = _connect(db_path)
    try:
        connection.execute("BEGIN IMMEDIATE")
        position_cache: dict[str, int] = {}
        for game, load_incident in iter_games(pgn_path):
            if load_incident is not None:
                summary["incidents"] += 1
                details.append(load_incident)
            if game is None:
                summary["discarded"] += 1
                continue
            if load_incident is not None:
                summary["discarded"] += 1
                continue
            quality = game_quality(game)
            if not quality["valida"]:
                summary["discarded"] += 1
                summary["incidents"] += 1
                details.append(
                    f"Partida descartada: {quality['motivo']} "
                    f"({quality['plies']} plies)"
                )
                continue

            try:
                fingerprint = game_fingerprint(game)
                detected_platform, platform_game_id = extract_platform_game_id(game)
                game_platform = _detect_platform(
                    game, platform, detected_platform
                )
                pgn_date = (
                    _parse_pgn_date(_header_value(game, "UTCDate"))
                    or _parse_pgn_date(_header_value(game, "Date"))
                )
                eco = _header_value(game, "ECO")
                opening = name_from_eco(
                    eco or "", _header_value(game, "ECOUrl") or ""
                ) or None
                time_control = _header_value(game, "TimeControl")
                rhythm_incidents: list[str] = []
                rhythm = classify_time_control(time_control, rhythm_incidents)
                for incident in rhythm_incidents:
                    summary["incidents"] += 1
                    details.append(incident)
                pgn_text = _pgn_text(game)
            except Exception as exc:
                summary["discarded"] += 1
                summary["incidents"] += 1
                details.append(f"No se pudo preparar una partida PGN: {exc}")
                continue

            duplicate = False
            if game_platform is not None and platform_game_id is not None:
                duplicate = connection.execute(
                    "SELECT 1 FROM games "
                    "WHERE platform = ? AND platform_game_id = ?",
                    (game_platform, platform_game_id),
                ).fetchone() is not None
            if not duplicate:
                duplicate = connection.execute(
                    "SELECT 1 FROM games WHERE fingerprint = ?",
                    (fingerprint,),
                ).fetchone() is not None
            if duplicate:
                summary["duplicates"] += 1
                continue

            headers = game.headers
            white_name = _header_value(game, "White")
            black_name = _header_value(game, "Black")
            cursor = connection.execute(
                """
                INSERT INTO games (
                    fingerprint, platform, platform_game_id, source, pgn_text,
                    white_name, black_name, white_account_id, black_account_id,
                    white_elo, black_elo, result, time_control, rhythm,
                    played_at_utc, pgn_date, eco, opening, initial_fen,
                    imported_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    fingerprint,
                    game_platform,
                    platform_game_id,
                    source or "pgn_file",
                    pgn_text,
                    white_name,
                    black_name,
                    _find_account_id(connection, game_platform, white_name),
                    _find_account_id(connection, game_platform, black_name),
                    _parse_elo(_header_value(game, "WhiteElo")),
                    _parse_elo(_header_value(game, "BlackElo")),
                    _header_value(game, "Result"),
                    time_control,
                    rhythm,
                    _played_at_utc(game),
                    pgn_date,
                    eco,
                    opening,
                    _header_value(game, "FEN"),
                    _now_utc(),
                ),
            )
            _index_game_moves(
                connection,
                int(cursor.lastrowid),
                game,
                position_cache,
            )
            summary["imported"] += 1
        connection.commit()
        return summary
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def list_games(
    db_path: str | Path,
    *,
    player_id: int | None = None,
    account_id: int | None = None,
) -> list[dict]:
    """Lista todas las partidas o limita el resultado a un jugador o cuenta."""
    initialize_database(db_path)
    clauses: list[str] = []
    parameters: list[int] = []
    if player_id is not None:
        clauses.append(
            """
            EXISTS (
                SELECT 1 FROM player_accounts AS account
                WHERE account.player_id = ?
                  AND account.id IN (games.white_account_id, games.black_account_id)
            )
            """
        )
        parameters.append(player_id)
    if account_id is not None:
        clauses.append(
            "(white_account_id = ? OR black_account_id = ?)"
        )
        parameters.extend((account_id, account_id))
    where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
    connection = _connect(db_path)
    try:
        rows = connection.execute(
            "SELECT * FROM games"
            + where
            + " ORDER BY played_at_utc IS NULL, played_at_utc, id",
            parameters,
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        connection.close()


def list_accounts(db_path: str | Path) -> list[dict]:
    """Lista cuentas y partidas asociadas, sin combinar plataformas."""
    initialize_database(db_path)
    connection = _connect(db_path)
    try:
        rows = connection.execute(
            """
            SELECT
                account.id,
                account.player_id,
                account.platform,
                account.username,
                player.display_name,
                COUNT(DISTINCT game.id) AS game_count
            FROM player_accounts AS account
            JOIN players AS player ON player.id = account.player_id
            LEFT JOIN games AS game
                ON game.white_account_id = account.id
                OR game.black_account_id = account.id
            GROUP BY account.id, player.display_name
            ORDER BY account.platform, account.username_norm
            """
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        connection.close()


def _validate_database(connection: sqlite3.Connection) -> None:
    result = connection.execute("PRAGMA quick_check").fetchone()
    if result is None or result[0] != "ok":
        raise ValueError("La base SQLite no pasó la comprobación de integridad")
    tables = {
        row[0]
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        )
    }
    version = connection.execute(
        "SELECT MAX(version) FROM schema_migrations"
    ).fetchone()[0]
    if version not in {1, _SCHEMA_VERSION}:
        raise ValueError("La versión del esquema del respaldo no es compatible")
    expected_tables = (
        _V1_EXPECTED_TABLES if version == 1 else _EXPECTED_TABLES
    )
    if not expected_tables.issubset(tables):
        raise ValueError("El archivo no contiene el esquema de Chess360 esperado")
    if connection.execute("PRAGMA foreign_key_check").fetchone() is not None:
        raise ValueError("El respaldo contiene relaciones inválidas")


def backup_database(db_path: str | Path, backup_path: str | Path) -> None:
    """Crea una copia coherente incluso si la base de origen usa WAL."""
    if Path(db_path).resolve() == Path(backup_path).resolve():
        raise ValueError("El respaldo debe tener una ruta distinta a la base")
    initialize_database(db_path)
    target_path = Path(backup_path)
    target_path.parent.mkdir(parents=True, exist_ok=True)
    source = _connect(db_path)
    destination: sqlite3.Connection | None = None
    try:
        destination = sqlite3.connect(target_path)
        destination.execute("PRAGMA foreign_keys = ON")
        destination.execute("PRAGMA journal_mode = WAL")
        _validate_database(source)
        source.backup(destination)
    finally:
        if destination is not None:
            destination.close()
        source.close()


def restore_database(backup_path: str | Path, db_path: str | Path) -> None:
    """Valida el respaldo antes de reemplazar la base local mediante SQLite backup."""
    if Path(backup_path).resolve() == Path(db_path).resolve():
        raise ValueError("El respaldo debe tener una ruta distinta a la base")
    backup_uri = f"{Path(backup_path).resolve().as_uri()}?mode=ro"
    with closing(sqlite3.connect(backup_uri, uri=True)) as validation:
        _validate_database(validation)

    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    source = sqlite3.connect(backup_uri, uri=True)
    destination: sqlite3.Connection | None = None
    try:
        destination = _connect(db_path)
        source.backup(destination)
        _validate_database(destination)
    finally:
        if destination is not None:
            destination.close()
        source.close()
    initialize_database(db_path)
