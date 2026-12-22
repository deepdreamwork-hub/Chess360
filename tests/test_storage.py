import json
import sqlite3
from pathlib import Path

import pytest

from src.chess360 import cli
from src.chess360.storage import (
    backup_database,
    create_player,
    create_player_account,
    ensure_player_account,
    get_schema_version,
    import_pgn_file,
    initialize_database,
    list_games,
    restore_database,
)


FIXTURES = Path(__file__).parent / "fixtures"


def _write_pgn(path, *, event="Friendly", site="https://www.chess.com"):
    path.write_text(
        f'[Event "{event}"]\n'
        f'[Site "{site}"]\n'
        '[White "Alice"]\n'
        '[Black "Bob"]\n'
        '[Result "1-0"]\n'
        '[TimeControl "300+0"]\n'
        '[WhiteElo ""]\n'
        '\n'
        '1. e4 {[%clk 0:04:59]} e5 (1... c5) 2. Nf3 Nc6 1-0\n',
        encoding="utf-8",
    )
    return path


def _write_moves_pgn(path, moves, *, event):
    path.write_text(
        f'[Event "{event}"]\n'
        '[Site "https://www.chess.com"]\n'
        '[White "Alice"]\n'
        '[Black "Bob"]\n'
        '[Result "1-0"]\n\n'
        f"{moves} 1-0\n",
        encoding="utf-8",
    )
    return path


def _return_database_to_v1(db_path):
    connection = sqlite3.connect(db_path)
    try:
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        if "game_moves" in tables:
            connection.execute("DROP TABLE game_moves")
        if "positions" in tables:
            connection.execute("DROP TABLE positions")
        connection.execute("DELETE FROM schema_migrations WHERE version > 1")
        connection.execute(
            "INSERT OR IGNORE INTO schema_migrations (version, applied_at) "
            "VALUES (1, '2026-01-01T00:00:00+00:00')"
        )
        connection.commit()
    finally:
        connection.close()


def _read_rows(db_path, query, parameters=()):
    connection = sqlite3.connect(db_path)
    try:
        return connection.execute(query, parameters).fetchall()
    finally:
        connection.close()


def test_opening_v1_database_migrates_games_and_backfills_moves(tmp_path):
    db_path = tmp_path / "legacy-v1.sqlite3"
    initialize_database(db_path)
    pgn = _write_pgn(tmp_path / "legacy.pgn")
    assert import_pgn_file(db_path, pgn)["imported"] == 1
    games_before = _read_rows(db_path, "SELECT * FROM games")

    _return_database_to_v1(db_path)
    initialize_database(db_path)

    assert get_schema_version(db_path) == 2
    assert _read_rows(db_path, "SELECT * FROM games") == games_before
    assert _read_rows(db_path, "SELECT COUNT(*) FROM games") == [(1,)]
    assert _read_rows(db_path, "SELECT COUNT(*) FROM game_moves")[0][0] > 0
    assert _read_rows(db_path, "SELECT COUNT(*) FROM positions")[0][0] > 0
    indexes = {
        row[1] for row in _read_rows(db_path, "PRAGMA index_list(game_moves)")
    }
    assert {
        "game_moves_position_before_idx",
        "game_moves_position_move_idx",
        "game_moves_position_after_idx",
        "game_moves_game_id_ply_idx",
    }.issubset(indexes)
    assert any(
        row[2] == "games" and row[6] == "CASCADE"
        for row in _read_rows(db_path, "PRAGMA foreign_key_list(game_moves)")
    )


def test_transposed_games_share_position_and_queries_find_both(tmp_path):
    import chess

    from src.chess360.storage import list_games_by_position

    db_path = tmp_path / "transpositions.sqlite3"
    initialize_database(db_path)
    first = _write_moves_pgn(
        tmp_path / "first.pgn", "1. d4 Nf6 2. c4 e6", event="Game one"
    )
    second = _write_moves_pgn(
        tmp_path / "second.pgn", "1. c4 e6 2. d4 Nf6", event="Game two"
    )
    assert import_pgn_file(db_path, first)["imported"] == 1
    assert import_pgn_file(db_path, second)["imported"] == 1

    board = chess.Board()
    for san in ("d4", "Nf6", "c4", "e6"):
        board.push_san(san)
    position_key = " ".join(board.fen(en_passant="legal").split()[:4])
    position_ids = _read_rows(
        db_path,
        "SELECT DISTINCT position_after_id FROM game_moves "
        "WHERE ply = 4 ORDER BY position_after_id",
    )

    assert len(position_ids) == 1
    games = list_games_by_position(db_path, board)
    assert len(games) == 2
    assert {game["id"] for game in games} == {
        row[0]
        for row in _read_rows(
            db_path,
            "SELECT DISTINCT game_id FROM game_moves "
            "WHERE position_after_id = ?",
            position_ids[0],
        )
    }
    assert _read_rows(
        db_path, "SELECT position_key FROM positions WHERE id = ?",
        position_ids[0],
    ) == [(position_key,)]


def test_available_moves_can_be_queried_by_board_or_fen(tmp_path):
    import chess

    from src.chess360.storage import get_available_moves

    db_path = tmp_path / "available-moves.sqlite3"
    initialize_database(db_path)
    pgn = _write_moves_pgn(
        tmp_path / "available.pgn",
        "1. e4 e5 2. Nf3 Nc6",
        event="Available moves",
    )
    assert import_pgn_file(db_path, pgn)["imported"] == 1

    board = chess.Board()
    board.push_san("e4")

    moves = get_available_moves(db_path, board)
    moves_from_fen = get_available_moves(db_path, board.fen())
    assert [(move["move_uci"], move["move_san"]) for move in moves] == [
        ("e7e5", "e5")
    ]
    assert moves_from_fen == moves


def test_position_keys_preserve_castling_rights_and_only_legal_en_passant():
    import chess

    from src.chess360.storage import get_position_key

    board = chess.Board("r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1")
    original_key = get_position_key(board)
    for uci in ("e1e2", "e8e7", "e2e1"):
        board.push_uci(uci)
    assert get_position_key(board) != original_key

    no_adjacent_pawn = chess.Board("4k3/8/8/4p3/8/8/8/4K3 w - e6 0 1")
    no_ep_square = chess.Board("4k3/8/8/4p3/8/8/8/4K3 w - - 0 1")
    assert get_position_key(no_adjacent_pawn) == get_position_key(no_ep_square)

    legal_ep = chess.Board("4k3/8/8/3Pp3/8/8/8/4K3 w - e6 0 1")
    legal_ep_absent = chess.Board("4k3/8/8/3Pp3/8/8/8/4K3 w - - 0 1")
    assert legal_ep.has_legal_en_passant()
    assert get_position_key(legal_ep) != get_position_key(legal_ep_absent)


def test_import_indexes_clocks_as_seconds_and_duplicates_add_no_rows(tmp_path):
    db_path = tmp_path / "clocks.sqlite3"
    initialize_database(db_path)
    pgn = _write_moves_pgn(
        tmp_path / "clocks.pgn",
        "1. e4 {[%clk 0:04:59]} e5 2. Nf3 Nc6",
        event="Clocked game",
    )

    assert import_pgn_file(db_path, pgn)["imported"] == 1
    counts_before = tuple(
        _read_rows(db_path, f"SELECT COUNT(*) FROM {table}")[0][0]
        for table in ("games", "game_moves", "positions")
    )
    clock_values = _read_rows(
        db_path, "SELECT ply, clock_sec FROM game_moves ORDER BY ply"
    )
    assert clock_values[0] == (1, 299.0)
    assert clock_values[1][1] is None

    duplicate = import_pgn_file(db_path, pgn)
    counts_after = tuple(
        _read_rows(db_path, f"SELECT COUNT(*) FROM {table}")[0][0]
        for table in ("games", "game_moves", "positions")
    )

    assert duplicate["duplicates"] == 1
    assert counts_after == counts_before


def test_initialization_creates_version_two_and_reopens_without_data_loss(tmp_path):
    db_path = tmp_path / "chess360.sqlite3"

    initialize_database(db_path)
    player_id = create_player(db_path, "Alex", is_owner=True)
    initialize_database(db_path)

    assert get_schema_version(db_path) == 2
    assert _read_rows(
        db_path, "SELECT display_name, is_owner FROM players WHERE id = ?",
        (player_id,),
    ) == [("Alex", 1)]
    assert _read_rows(db_path, "PRAGMA journal_mode") == [("wal",)]
    game_columns = {
        row[1] for row in _read_rows(db_path, "PRAGMA table_info(games)")
    }
    assert {
        "fingerprint",
        "platform_game_id",
        "pgn_text",
        "white_account_id",
        "black_account_id",
        "played_at_utc",
        "pgn_date",
        "rhythm",
        "eco",
    }.issubset(game_columns)
    assert any(
        row[1] == "games_platform_game_id_unique" and row[4] == 1
        for row in _read_rows(db_path, "PRAGMA index_list(games)")
    )
    with pytest.raises(sqlite3.IntegrityError):
        create_player_account(db_path, 999999, "chess.com", "missing-player")


def test_reimporting_fixture_corpus_counts_duplicates_without_new_rows(tmp_path):
    db_path = tmp_path / "corpus.sqlite3"
    corpus = FIXTURES / "corpus_base.pgn"
    initialize_database(db_path)

    first = import_pgn_file(db_path, corpus)
    initial_count = _read_rows(db_path, "SELECT COUNT(*) FROM games")[0][0]
    second = import_pgn_file(db_path, corpus)

    assert first["imported"] == initial_count == 3
    assert first["discarded"] == 1
    assert second["imported"] == 0
    assert second["duplicates"] == first["imported"]
    assert _read_rows(db_path, "SELECT COUNT(*) FROM games")[0][0] == initial_count


def test_corrupt_and_incomplete_games_do_not_stop_the_import_batch(tmp_path):
    db_path = tmp_path / "errors.sqlite3"
    initialize_database(db_path)

    summary = import_pgn_file(db_path, FIXTURES / "corpus_errores.pgn")

    assert summary["imported"] == 2
    assert summary["discarded"] == 1
    assert summary["incidents"]
    assert _read_rows(db_path, "SELECT COUNT(*) FROM games") == [(2,)]


@pytest.mark.parametrize(
    "site",
    [
        "https://www.chess.com/game/live/1234567890",
        "https://lichess.org/AbCd1234",
    ],
)
def test_platform_game_id_deduplicates_even_when_other_headers_change(
    tmp_path, site
):
    db_path = tmp_path / "platform-id.sqlite3"
    initialize_database(db_path)
    first = _write_pgn(
        tmp_path / "first.pgn", site=site,
    )
    second = _write_pgn(
        tmp_path / "second.pgn", event="Changed event metadata", site=site,
    )
    second_text = second.read_text(encoding="utf-8").replace(
        '[White "Alice"]', '[White "Alice"]\n[Date "2026.01.01"]'
    )
    second.write_text(second_text, encoding="utf-8")

    assert import_pgn_file(db_path, first)["imported"] == 1
    summary = import_pgn_file(db_path, second)

    assert summary["imported"] == 0
    assert summary["duplicates"] == 1
    assert _read_rows(db_path, "SELECT COUNT(*) FROM games") == [(1,)]


def test_distinct_games_with_the_same_opening_are_not_fingerprint_collisions(
    tmp_path,
):
    db_path = tmp_path / "same-opening.sqlite3"
    initialize_database(db_path)
    first = _write_pgn(tmp_path / "first.pgn", event="Game one")
    second = tmp_path / "second.pgn"
    second.write_text(
        first.read_text(encoding="utf-8").replace(
            "2. Nf3 Nc6", "2. Bc4 Nc6"
        ).replace('[Event "Game one"]', '[Event "Game two"]'),
        encoding="utf-8",
    )

    summary = import_pgn_file(db_path, first)
    other = import_pgn_file(db_path, second)

    assert summary["imported"] == other["imported"] == 1
    assert _read_rows(db_path, "SELECT COUNT(*) FROM games") == [(2,)]


def test_same_username_on_different_platforms_stays_in_separate_players(tmp_path):
    db_path = tmp_path / "homonyms.sqlite3"
    initialize_database(db_path)
    chesscom_player = create_player(db_path, "Alex (Chess.com)")
    lichess_player = create_player(db_path, "Alex (Lichess)")

    chesscom_account = create_player_account(
        db_path, chesscom_player, "chess.com", "Alex"
    )
    lichess_account = create_player_account(
        db_path, lichess_player, "lichess", "Alex"
    )

    assert chesscom_account != lichess_account
    assert _read_rows(
        db_path,
        "SELECT player_id, platform FROM player_accounts ORDER BY platform",
    ) == [(chesscom_player, "chess.com"), (lichess_player, "lichess")]
    with pytest.raises(sqlite3.IntegrityError):
        create_player_account(db_path, chesscom_player, "lichess", "Alex")


def test_import_preserves_optional_metadata_as_null_and_pgn_details(tmp_path):
    db_path = tmp_path / "nullable.sqlite3"
    initialize_database(db_path)
    pgn = tmp_path / "undated-no-elo.pgn"
    _write_pgn(pgn)
    pgn.write_text(
        pgn.read_text(encoding="utf-8")
        .replace('[WhiteElo ""]\n', "")
        .replace('[TimeControl "300+0"]\n', ""),
        encoding="utf-8",
    )

    summary = import_pgn_file(db_path, pgn)
    row = _read_rows(
        db_path,
        "SELECT pgn_text, white_elo, black_elo, played_at_utc, pgn_date, "
        "rhythm FROM games",
    )[0]

    assert summary["imported"] == 1
    assert row[1:5] == (None, None, None, None)
    assert row[5] == "sin_tiempo"
    assert "[%clk 0:04:59]" in row[0]
    assert "c5" in row[0]
    assert "[Date" not in row[0]


def test_import_links_games_to_explicitly_created_accounts_for_player_queries(
    tmp_path,
):
    db_path = tmp_path / "player-games.sqlite3"
    initialize_database(db_path)
    player_id = create_player(db_path, "Alice")
    account_id = create_player_account(db_path, player_id, "chess.com", "Alice")
    pgn = _write_pgn(tmp_path / "account-games.pgn")

    import_pgn_file(db_path, pgn)

    assert len(list_games(db_path, player_id=player_id)) == 1
    assert len(list_games(db_path, account_id=account_id)) == 1
    assert len(list_games(db_path)) == 1


def test_backup_restore_is_wal_consistent_and_corrupt_backup_is_rejected(tmp_path):
    db_path = tmp_path / "live.sqlite3"
    backup_path = tmp_path / "backup.sqlite3"
    initialize_database(db_path)
    import_pgn_file(
        db_path, _write_pgn(tmp_path / "original.pgn", event="Original")
    )

    backup_database(db_path, backup_path)
    import_pgn_file(db_path, _write_pgn(tmp_path / "later.pgn", event="Later"))
    connection = sqlite3.connect(db_path)
    try:
        connection.execute("DELETE FROM games")
        connection.commit()
    finally:
        connection.close()
    restore_database(backup_path, db_path)

    assert [game["white_name"] for game in list_games(db_path)] == ["Alice"]
    corrupt_path = tmp_path / "corrupt.sqlite3"
    corrupt_path.write_bytes(b"not a sqlite database")
    with pytest.raises((ValueError, sqlite3.DatabaseError)):
        restore_database(corrupt_path, db_path)
    assert [game["white_name"] for game in list_games(db_path)] == ["Alice"]


def test_restoring_v1_backup_migrates_and_preserves_existing_game_data(tmp_path):
    source_path = tmp_path / "legacy-source.sqlite3"
    backup_path = tmp_path / "legacy-backup.sqlite3"
    restored_path = tmp_path / "restored.sqlite3"
    initialize_database(source_path)
    import_pgn_file(
        source_path,
        _write_pgn(tmp_path / "legacy-game.pgn", event="Legacy game"),
    )
    game_rows_before = _read_rows(source_path, "SELECT * FROM games")

    _return_database_to_v1(source_path)
    source = sqlite3.connect(source_path)
    backup = sqlite3.connect(backup_path)
    try:
        source.backup(backup)
    finally:
        backup.close()
        source.close()

    restore_database(backup_path, restored_path)

    assert get_schema_version(restored_path) == 2
    assert _read_rows(restored_path, "SELECT * FROM games") == game_rows_before
    assert _read_rows(restored_path, "SELECT COUNT(*) FROM game_moves")[0][0] > 0


def _run_cli(monkeypatch, arguments):
    monkeypatch.setattr("sys.argv", ["chess360", *map(str, arguments)])
    return cli.main()


def test_cli_imports_pgn_incrementally_and_reports_duplicates(
    tmp_path, monkeypatch, capsys,
):
    db_path = tmp_path / "cli.sqlite3"
    pgn_path = FIXTURES / "corpus_base.pgn"
    output_path = tmp_path / "output"
    arguments = [
        pgn_path,
        "--usuario", "Alice",
        "--sitio", "chess.com",
        "--db", db_path,
        "--salida", output_path,
    ]

    assert _run_cli(monkeypatch, arguments) == 0
    first_output = capsys.readouterr().out
    assert "3 nuevas" in first_output
    assert "0 duplicadas" in first_output

    assert _run_cli(monkeypatch, arguments) == 0
    second_output = capsys.readouterr().out
    assert "0 nuevas" in second_output
    assert "3 duplicadas" in second_output
    assert len(list_games(db_path)) == 3


def test_cli_builds_report_from_local_library_without_downloading(
    tmp_path, monkeypatch, capsys,
):
    db_path = tmp_path / "library.sqlite3"
    pgn_path = FIXTURES / "corpus_base.pgn"
    output_path = tmp_path / "library-output"
    assert _run_cli(
        monkeypatch,
        [
            pgn_path,
            "--usuario", "Alice",
            "--sitio", "chess.com",
            "--db", db_path,
            "--salida", output_path,
        ],
    ) == 0

    def unexpected_download(*args, **kwargs):
        pytest.fail("La biblioteca local no debe acceder a la red")

    monkeypatch.setattr(cli, "download_history", unexpected_download)
    monkeypatch.setattr(cli, "fetch_player_stats", unexpected_download)
    assert _run_cli(
        monkeypatch,
        [
            "--desde-biblioteca",
            "--usuario", "Alice",
            "--estadisticas-publicas",
            "--db", db_path,
            "--salida", output_path,
        ],
    ) == 0

    report_files = list(output_path.glob("chess360_*/analisis.json"))
    assert report_files
    report = json.loads(report_files[-1].read_text(encoding="utf-8"))
    assert report["usuario"] == "Alice"
    assert report["partidas_totales"] == 3
    output = capsys.readouterr().out
    assert "Alice: 3 partidas" in output
    assert "se omiten estadísticas públicas" in output


def test_cli_backup_and_restore_round_trip(tmp_path, monkeypatch):
    db_path = tmp_path / "cli.sqlite3"
    backup_path = tmp_path / "backup.db"
    pgn_path = FIXTURES / "corpus_base.pgn"
    assert _run_cli(
        monkeypatch,
        [
            pgn_path,
            "--usuario", "Alice",
            "--sitio", "chess.com",
            "--db", db_path,
            "--salida", tmp_path / "output",
        ],
    ) == 0
    assert _run_cli(
        monkeypatch, ["--db", db_path, "--backup", backup_path]
    ) == 0
    assert backup_path.exists()

    import_pgn_file(
        db_path,
        _write_pgn(tmp_path / "later.pgn", event="A later game"),
        platform="chess.com",
    )
    assert len(list_games(db_path)) == 4

    assert _run_cli(
        monkeypatch, ["--db", db_path, "--restaurar", backup_path]
    ) == 0
    assert len(list_games(db_path)) == 3


def test_cli_can_analyze_without_creating_or_updating_library(
    tmp_path, monkeypatch, capsys,
):
    db_path = tmp_path / "not-saved.sqlite3"
    assert _run_cli(
        monkeypatch,
        [
            FIXTURES / "corpus_base.pgn",
            "--usuario", "Alice",
            "--db", db_path,
            "--sin-guardar",
            "--salida", tmp_path / "output",
        ],
    ) == 0

    assert not db_path.exists()
    assert "Importación SQLite" not in capsys.readouterr().out


def test_streamlit_backup_helpers_restore_only_validated_database(tmp_path):
    from app import _backup_bytes, _restore_uploaded_backup

    source_db = tmp_path / "source.db"
    ensure_player_account(source_db, "chess.com", "Alice")
    import_pgn_file(
        source_db,
        FIXTURES / "corpus_base.pgn",
        platform="chess.com",
    )
    backup_content = _backup_bytes(source_db)
    restored_db = tmp_path / "restored" / "chess360.db"

    _restore_uploaded_backup(restored_db, backup_content)
    assert len(list_games(restored_db)) == 3

    with pytest.raises((ValueError, sqlite3.DatabaseError)):
        _restore_uploaded_backup(restored_db, b"not a database")
    assert len(list_games(restored_db)) == 3


def test_streamlit_reopens_with_a_persisted_library_and_loads_analysis(
    tmp_path, monkeypatch,
):
    from streamlit.testing.v1 import AppTest

    db_path = tmp_path / "streamlit.sqlite3"
    monkeypatch.setenv("CHESS360_DB_PATH", str(db_path))
    pgn = (
        '[Event "Friendly"]\n[Site "https://www.chess.com"]\n'
        '[White "Alice"]\n[Black "Bob"]\n[Result "1-0"]\n'
        '[TimeControl "300+0"]\n[Date "2026.01.05"]\n'
        '[UTCDate "2026.01.05"]\n[UTCTime "14:00:00"]\n\n'
        "1. e4 e5 2. Nf3 Nc6 1-0\n"
    ).encode("utf-8")
    app_path = Path(__file__).parent.parent / "app.py"

    first_session = AppTest.from_file(app_path, default_timeout=30).run()
    assert not first_session.exception
    first_session.file_uploader[0].set_value(
        ("alice.pgn", pgn, "application/x-chess-pgn")
    )
    first_session.text_input[0].set_value("Alice")
    first_session.selectbox[0].set_value("UTC")
    next(
        button for button in first_session.button
        if button.label == "Analizar PGN"
    ).click().run()
    assert not first_session.exception
    assert "1 nueva" in " ".join(item.value for item in first_session.success)

    next(
        button for button in first_session.button
        if button.label == "Analizar PGN"
    ).click().run()
    assert not first_session.exception
    assert "0 nuevas" in " ".join(item.value for item in first_session.success)
    assert "1 duplicada" in " ".join(item.value for item in first_session.success)

    reopened_session = AppTest.from_file(app_path, default_timeout=30).run()
    assert not reopened_session.exception
    assert not reopened_session.session_state.get("chess360_report")
    reopened_session.radio[0].set_value("Biblioteca local").run()
    assert not reopened_session.exception
    account_selector = next(
        item for item in reopened_session.selectbox
        if item.label == "Cuenta guardada"
    )
    assert any(
        "chess.com" in option and "Alice" in option
        for option in account_selector.options
    )
    next(
        item for item in reopened_session.selectbox
        if item.label == "Zona horaria del jugador"
    ).set_value("UTC").run()
    next(
        button for button in reopened_session.button
        if button.label == "Cargar análisis guardado"
    ).click().run()

    assert not reopened_session.exception
    assert reopened_session.session_state["chess360_report"]["partidas_totales"] == 1
