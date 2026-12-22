import io

from src.chess360.analysis import (
    analyze_pgn,
    classify_time_control,
    effectiveness,
)
from src.chess360.metrics import (
    add_percentages,
    classify_endgame,
    endgame_entry_from_board,
    analyze_heuristic_patterns,
)
from src.chess360 import metrics as metrics_module
from src.chess360.openings import name_from_eco, repertoire_deviation
import chess
import chess.pgn


def _analyze_c60_deviation(tmp_path):
    pgn_path = tmp_path / "c60-deviation.pgn"
    pgn_path.write_text(
        '[Event "Friendly"]\n[White "Alice"]\n[Black "Bob"]\n'
        '[Result "1-0"]\n[ECO "C60"]\n[TimeControl "300+0"]\n'
        '[Date "2026.01.05"]\n[UTCDate "2026.01.05"]\n'
        '[UTCTime "12:00:00"]\n\n1. e4 e5 2. Nf3 Nc6 3. c4 1-0\n',
        encoding="utf-8",
    )
    return analyze_pgn(pgn_path, "Alice", timezone_name="UTC")


def _analyze_pgn_from_san(tmp_path, san_moves, username, white="Alice"):
    game = chess.pgn.Game()
    game.headers.update({
        "White": white,
        "Black": "Bob" if white.lower() == username.lower() else username,
        "Result": "1-0",
        "ECO": "B70",
    })
    board = game.board()
    node = game
    for san in san_moves:
        move = board.parse_san(san)
        node = node.add_variation(move)
        board.push(move)

    pgn_path = tmp_path / "deviation.pgn"
    pgn_path.write_text(
        game.accept(chess.pgn.StringExporter()),
        encoding="utf-8",
    )
    return analyze_pgn(pgn_path, username)


def _write_tilt_games(tmp_path, games, name):
    pgn = tmp_path / name
    records = []
    for game_date, end_time, result in games:
        headers = (
            '[Event "Live Chess"]\n'
            '[White "Alice"]\n'
            '[Black "Bob"]\n'
            f'[Result "{result}"]\n'
            '[TimeControl "180+0"]\n'
            f'[Date "{game_date}"]\n'
        )
        if end_time is not None:
            headers += f'[EndTime "{end_time} GMT+0000"]\n'
        records.append(f"{headers}\n1. e4 e5 {result}\n")
    pgn.write_text("\n".join(records), encoding="utf-8")
    return pgn


def _write_final_conversion_games(tmp_path):
    pgn_path = tmp_path / "final-conversion.pgn"
    records = []
    scenarios = [
        ("torres", "1-0", ["Ra2", "Rh7"]),
        ("peones", "0-1", ["d3", "d6"]),
        ("sin_final", "1-0", ["e4", "e5"]),
    ]
    for index, (category, result, moves) in enumerate(scenarios, start=1):
        game = chess.pgn.Game()
        if category == "torres":
            board = chess.Board(None)
            for square, piece in (
                (chess.E1, chess.Piece(chess.KING, chess.WHITE)),
                (chess.E8, chess.Piece(chess.KING, chess.BLACK)),
                (chess.A1, chess.Piece(chess.ROOK, chess.WHITE)),
                (chess.H8, chess.Piece(chess.ROOK, chess.BLACK)),
            ):
                board.set_piece_at(square, piece)
            game.setup(board)
        elif category == "peones":
            board = chess.Board(None)
            for square, piece in (
                (chess.E1, chess.Piece(chess.KING, chess.WHITE)),
                (chess.E8, chess.Piece(chess.KING, chess.BLACK)),
                (chess.D2, chess.Piece(chess.PAWN, chess.WHITE)),
                (chess.D7, chess.Piece(chess.PAWN, chess.BLACK)),
            ):
                board.set_piece_at(square, piece)
            game.setup(board)
        game.headers.update({
            "White": "Alice",
            "Black": "Bob",
            "Result": result,
            "TimeControl": "300+0",
            "Date": f"2026.01.0{index}",
            "UTCDate": f"2026.01.0{index}",
        })
        board = game.board()
        node = game
        for san in moves:
            move = board.parse_san(san)
            node = node.add_variation(move)
            board.push(move)
        records.append(game.accept(chess.pgn.StringExporter()))
    pgn_path.write_text("\n\n".join(records), encoding="utf-8")
    return pgn_path


def test_tilt_and_current_streak_are_independent_of_pgn_order(tmp_path):
    games = [
        ("2026.12.10", "12:00:00", "0-1"),
        ("2026.12.10", "12:01:00", "0-1"),
        ("2026.12.10", "12:02:00", "1-0"),
    ]
    ascending = analyze_pgn(
        _write_tilt_games(tmp_path, games, "ascending.pgn"),
        "Alice",
        timezone_name="UTC",
    )
    descending = analyze_pgn(
        _write_tilt_games(tmp_path, reversed(games), "descending.pgn"),
        "Alice",
        timezone_name="UTC",
    )

    assert ascending["tilt"] == descending["tilt"]
    assert ascending["racha_actual"] == descending["racha_actual"]
    assert ascending["tilt"]["partidas"] == 2
    assert ascending["racha_actual"] == 1


def test_undated_game_does_not_interrupt_timed_tilt_sequence(tmp_path):
    games = [
        ("2026.12.10", "12:00:00", "0-1"),
        ("2026.12.10", None, "1-0"),
        ("2026.12.10", "12:01:00", "0-1"),
    ]
    report = analyze_pgn(
        _write_tilt_games(tmp_path, games, "mixed-dates.pgn"),
        "Alice",
        timezone_name="UTC",
    )

    assert report["tilt"]["partidas"] == 1
    assert report["tilt"]["derrotas"] == 1
    assert report["racha_actual"] == 1


def test_filter_report_recalculates_tilt_with_report_criteria(tmp_path):
    from src.chess360.analysis import filter_report

    games = [
        ("2026.12.10", "12:00:00", "0-1"),
        ("2026.12.10", "12:10:00", "0-1"),
    ]
    report = analyze_pgn(
        _write_tilt_games(tmp_path, games, "filter-tilt.pgn"),
        "Alice",
        timezone_name="UTC",
    )
    report["criterio_tilt"]["racha_derrotas"] = 1

    filtered = filter_report(report, None, None, "Todos", "Todos")

    assert filtered["tilt"]["partidas"] == 1
    assert filtered["tilt"]["derrotas"] == 1


def test_filter_report_preserves_repertoire_deviation_for_all_filters(tmp_path):
    from app import _filter_report

    report = _analyze_c60_deviation(tmp_path)
    for rhythm, color in (("Todos", "Todos"), ("blitz", "Blancas")):
        filtered = _filter_report(report, None, None, rhythm, color)

        assert filtered["repertorio"][0]["desviaciones"] == [
            {"jugada": "c4", "partidas": 1},
        ]
        assert filtered["repertorio"][0]["ultimas_jugadas_teoricas"] == [
            {"jugada": "Nc6", "partidas": 1},
        ]


def test_filter_report_applies_individual_date_bounds_and_keeps_undated_games(
    tmp_path,
):
    from datetime import date
    from app import _filter_report

    report = _analyze_c60_deviation(tmp_path)
    game = report["partidas"][0]
    before = {**game, "fecha_local": "2026-01-04T12:00:00"}
    after = {**game, "fecha_local": "2026-01-06T12:00:00"}
    undated = {**game, "fecha_local": None, "fecha_argentina": None}
    report["partidas"] = [before, game, after, undated]

    starting = _filter_report(
        report, date(2026, 1, 5), None, "Todos", "Todos",
    )
    ending = _filter_report(
        report, None, date(2026, 1, 5), "Todos", "Todos",
    )
    unbounded = _filter_report(report, None, None, "Todos", "Todos")

    assert [item["fecha_local"] for item in starting["partidas"]] == [
        "2026-01-05T12:00:00", "2026-01-06T12:00:00",
    ]
    assert [item["fecha_local"] for item in ending["partidas"]] == [
        "2026-01-04T12:00:00", "2026-01-05T12:00:00",
    ]
    assert len(unbounded["partidas"]) == 4
    assert undated in unbounded["partidas"]


def test_filtered_heatmap_uses_spanish_weekday_without_strftime(monkeypatch, tmp_path):
    from datetime import datetime
    import app
    from src.chess360 import analysis

    report = _analyze_c60_deviation(tmp_path)

    class ParsedDate:
        def __init__(self, value):
            self.value = value

        def date(self):
            return self.value.date()

        def weekday(self):
            return self.value.weekday()

        def strftime(self, _format):
            raise AssertionError("El día de semana no debe depender de strftime")

    class DateTimeWithoutStrftime:
        @staticmethod
        def fromisoformat(value):
            return ParsedDate(datetime.fromisoformat(value))

    monkeypatch.setattr(app, "datetime", DateTimeWithoutStrftime)
    monkeypatch.setattr(analysis, "datetime", DateTimeWithoutStrftime)

    from app import _filter_report

    filtered = _filter_report(
        report, None, None, "Todos", "Todos",
    )

    assert "Lunes" in filtered["mapa_calor"]


def test_chessground_board_passes_orientation_with_white_default(monkeypatch):
    from src.chess360 import chessground_component

    calls = []
    monkeypatch.setattr(
        chessground_component,
        "_COMPONENT",
        lambda **arguments: calls.append(arguments),
    )
    arguments = {
        "fen": chess.STARTING_FEN,
        "turn_color": "white",
        "dests": {},
        "last_move": None,
        "check": False,
        "key": "orientation-test",
    }

    chessground_component.chessground_board(**arguments, orientation="white")
    chessground_component.chessground_board(**arguments, orientation="black")
    chessground_component.chessground_board(**arguments)

    assert [call["orientation"] for call in calls] == [
        "white", "black", "white",
    ]


def test_interactive_board_keeps_initial_orientation_after_move(monkeypatch):
    import app as app_module

    initial_fen = "4k3/8/8/8/8/8/8/4K3 b - - 0 1"
    session_state = {}
    actions = iter([
        None,
        {"id": "black-move", "from": "e8", "to": "e7"},
        None,
    ])
    rendered = []

    def fake_chessground_board(**arguments):
        rendered.append(arguments)
        return next(actions)

    monkeypatch.setattr(app_module.st, "session_state", session_state)
    monkeypatch.setattr(app_module.st, "button", lambda *args, **kwargs: False)
    monkeypatch.setattr(app_module.st, "rerun", lambda: None)
    monkeypatch.setattr(app_module, "chessground_board", fake_chessground_board)

    app_module._render_interactive_board(initial_fen, "orientation-test")
    app_module._render_interactive_board(initial_fen, "orientation-test")
    app_module._render_interactive_board(initial_fen, "orientation-test")

    assert rendered[0]["orientation"] == "black"
    assert rendered[-1]["turn_color"] == "white"
    assert rendered[-1]["orientation"] == "black"


def test_effectiveness_draw():
    assert effectiveness(2, 1, 1) == 62.5


def test_classify_time_control_by_estimated_time():
    cases = {
        "10+0": "bala",
        "15+10": "blitz",
        "120+1": "bala",
        "180+0": "blitz",
        "180+2": "blitz",
        "300+0": "blitz",
        "300+0:5400+30": "blitz",
        "600+0": "rapida",
        "600+5": "rapida",
        "900+10": "rapida",
        "1800+0": "rapida",
        "1800.1+0": "clasica",
        "5400+30": "clasica",
        "40/5400+30": "clasica",
        "1/86400": "correspondencia",
        "-": "sin_tiempo",
        "?": "sin_tiempo",
        "*": "sin_tiempo",
        None: "sin_tiempo",
        "": "sin_tiempo",
        "abc": "sin_tiempo",
        "-10+0": "sin_tiempo",
    }

    for control, expected in cases.items():
        incidents = []
        assert classify_time_control(control, incidents) == expected
        if control in {"abc", "-10+0"}:
            assert incidents


def test_corrupt_game_does_not_stop_pgn(tmp_path):
    pgn = tmp_path / "games.pgn"
    pgn.write_text(
        '[Event "Uno"]\n'
        '[White "Alice"]\n'
        '[Black "Bob"]\n'
        '[Result "1-0"]\n'
        '[TimeControl "300+2"]\n'
        '[UTCDate "2026.01.05"]\n'
        '[UTCTime "15:30:00"]\n'
        "\n"
        "1. e4 e5 2. Nf3 Nc6 1-0\n\n"
        "[Event Corrupto\n"
        '[White "Alice"]\n',
        encoding="utf-8",
    )
    report = analyze_pgn(pgn, "alice")
    assert report["partidas_totales"] == 1
    assert len(report["incidencias"]) >= 0
    assert report["partidas"][0]["apertura"] == "e4 e5 Nf3 Nc6"
    assert report["partidas"][0]["posiciones_fen"]


def test_base_fixture_reports_expected_games_rhythms_and_clocks():
    from pathlib import Path

    pgn = Path(__file__).parent / "fixtures" / "corpus_base.pgn"
    report = analyze_pgn(pgn, "Alice", timezone_name="UTC")

    assert report["partidas_totales"] == 3
    assert report["victorias"] == 1
    assert report["derrotas"] == 1
    assert report["tablas"] == 1
    assert report["efectividad_pct"] == 50.0
    assert {
        rhythm: report["por_ritmo"][rhythm]["partidas"]
        for rhythm in ("blitz", "rapida", "clasica")
    } == {"blitz": 1, "rapida": 1, "clasica": 1}
    assert report["partidas_descartadas_total"] == 1
    assert report["partidas_descartadas"][0]["motivo"] == "partida_abortada"
    assert report["partidas"][0]["reloj_final_seg"] == 299
    assert report["partidas"][1]["reloj_final_seg"] is None


def test_error_fixture_keeps_usable_games_and_reports_parse_error():
    from pathlib import Path

    pgn = Path(__file__).parent / "fixtures" / "corpus_errores.pgn"
    report = analyze_pgn(pgn, "Alice", timezone_name="UTC")

    assert report["partidas_totales"] == 3
    assert report["partidas"][1]["plies"] == 4
    assert any("illegal san" in incident for incident in report["incidencias"])


def test_percentages_by_color_and_rhythm():
    result = add_percentages({
        "Blancas": {"partidas": 4, "victorias": 2, "derrotas": 1, "tablas": 1},
        "blitz": {"partidas": 2, "victorias": 1, "derrotas": 1, "tablas": 0},
    })
    assert result["Blancas"]["victorias_pct"] == 50.0
    assert result["Blancas"]["derrotas_pct"] == 25.0
    assert result["Blancas"]["tablas_pct"] == 25.0
    assert result["blitz"]["derrotas_pct"] == 50.0


def test_endgame_classification():
    board = chess.Board()
    board.clear()
    board.set_piece_at(chess.E1, chess.Piece(chess.KING, chess.WHITE))
    board.set_piece_at(chess.E8, chess.Piece(chess.KING, chess.BLACK))
    board.set_piece_at(chess.D7, chess.Piece(chess.PAWN, chess.WHITE))
    assert classify_endgame(board) == "peones"


def test_endgame_entry_uses_transition_not_final_position():
    board = chess.Board(None)
    board.set_piece_at(chess.E1, chess.Piece(chess.KING, chess.WHITE))
    board.set_piece_at(chess.E8, chess.Piece(chess.KING, chess.BLACK))
    board.set_piece_at(chess.A1, chess.Piece(chess.ROOK, chess.WHITE))
    board.set_piece_at(chess.A8, chess.Piece(chess.ROOK, chess.BLACK))
    board.set_piece_at(chess.C1, chess.Piece(chess.BISHOP, chess.WHITE))
    board.set_piece_at(chess.B8, chess.Piece(chess.KNIGHT, chess.BLACK))
    entry = endgame_entry_from_board(board, 42)
    assert entry["detectado"] is True
    assert entry["categoria"] == "torres+piezas_menores"
    assert entry["fase"] == "final"


def test_endgame_phase_is_based_on_material_even_at_ply_24():
    board = chess.Board(None)
    board.set_piece_at(chess.E1, chess.Piece(chess.KING, chess.WHITE))
    board.set_piece_at(chess.E8, chess.Piece(chess.KING, chess.BLACK))
    board.set_piece_at(chess.A1, chess.Piece(chess.ROOK, chess.WHITE))
    board.set_piece_at(chess.A8, chess.Piece(chess.ROOK, chess.BLACK))
    board.set_piece_at(chess.C1, chess.Piece(chess.BISHOP, chess.WHITE))
    board.set_piece_at(chess.B8, chess.Piece(chess.KNIGHT, chess.BLACK))

    entry = endgame_entry_from_board(board, 24)

    assert entry["detectado"] is True
    assert entry["fase"] == "final"
    assert metrics_module.classify_phase(board, 24) == "final"


def test_long_game_with_full_material_remains_middlegame_at_ply_50():
    board = chess.Board()

    assert metrics_module.classify_phase(board, 50) == "medio_juego"
    assert endgame_entry_from_board(board, 50)["detectado"] is False


def test_phase_stays_endgame_after_later_material_increases():
    board = chess.Board()

    assert metrics_module.classify_phase(board, 50, endgame_reached=True) == "final"


def test_queen_only_endgame_is_detected_as_dama():
    board = chess.Board(None)
    board.set_piece_at(chess.E1, chess.Piece(chess.KING, chess.WHITE))
    board.set_piece_at(chess.E8, chess.Piece(chess.KING, chess.BLACK))
    board.set_piece_at(chess.A1, chess.Piece(chess.QUEEN, chess.WHITE))
    board.set_piece_at(chess.A8, chess.Piece(chess.QUEEN, chess.BLACK))
    board.set_piece_at(chess.B2, chess.Piece(chess.PAWN, chess.WHITE))
    board.set_piece_at(chess.B7, chess.Piece(chess.PAWN, chess.BLACK))

    entry = endgame_entry_from_board(board, 24)

    assert entry["detectado"] is True
    assert entry["categoria"] == "dama"
    assert entry["fase"] == "final"


def _game_with_move_cycles(board, plies, cycles):
    game = chess.pgn.Game()
    if board is not None:
        game.setup(board)
    current_board = game.board()
    node = game
    move_counts = {chess.WHITE: 0, chess.BLACK: 0}
    for _ in range(plies):
        color = current_board.turn
        move_index = move_counts[color] % len(cycles[color])
        move = current_board.parse_san(cycles[color][move_index])
        node = node.add_variation(move)
        current_board.push(move)
        move_counts[color] += 1
        node.set_clock(600 - move_counts[color] * 5)
    return game


def test_heuristic_time_phases_follow_endgame_material():
    endgame_board = chess.Board(None)
    endgame_board.set_piece_at(chess.A1, chess.Piece(chess.KING, chess.WHITE))
    endgame_board.set_piece_at(chess.H8, chess.Piece(chess.KING, chess.BLACK))
    endgame_board.set_piece_at(chess.B2, chess.Piece(chess.PAWN, chess.WHITE))
    endgame_board.set_piece_at(chess.G7, chess.Piece(chess.PAWN, chess.BLACK))
    short_game = _game_with_move_cycles(
        endgame_board,
        25,
        {chess.WHITE: ("Ka2", "Ka1"), chess.BLACK: ("Kh7", "Kh8")},
    )
    long_game = _game_with_move_cycles(
        chess.Board(),
        50,
        {chess.WHITE: ("Na3", "Nb1"), chess.BLACK: ("Na6", "Nb8")},
    )

    short_phases = analyze_heuristic_patterns(short_game, True)["tiempo_por_fase"]
    long_phases = analyze_heuristic_patterns(long_game, True)["tiempo_por_fase"]

    assert short_phases["final"]["movimientos"] == 12
    assert short_phases["medio"]["movimientos"] == 0
    assert long_phases["apertura"]["movimientos"] == 9
    assert long_phases["medio"]["movimientos"] == 15
    assert long_phases["final"]["movimientos"] == 0


def test_truncated_game_is_reported_and_excluded(tmp_path):
    pgn = tmp_path / "truncated.pgn"
    pgn.write_text(
        '[Event "Corta"]\n[White "Alice"]\n[Black "Bob"]\n'
        '[Result "1-0"]\n\n1. e4 1-0\n',
        encoding="utf-8",
    )
    report = analyze_pgn(pgn, "alice")
    assert report["partidas_totales"] == 0
    assert report["partidas_descartadas_total"] == 1
    assert report["partidas_descartadas"][0]["motivo"] == "partida_sin_desarrollo"


def test_opening_name_and_deviation():
    assert name_from_eco("C60") == "Apertura española"
    deviation = repertoire_deviation("C60", ["e4", "e5", "Nf3", "Nc6", "c4"])
    assert deviation["ultima_jugada_teorica"] == "Nc6"
    assert deviation["desviacion"] == "c4"


def test_opening_name_from_chess_com_urls_omits_move_sequences():
    first_scotch_url = (
        "https://www.chess.com/openings/"
        "Four-Knights-Game-Scotch-Variation-Accepted-5.Nxd4-Bc5-6.Be3"
    )
    later_scotch_url = (
        "https://www.chess.com/openings/"
        "Four-Knights-Game-Scotch-Variation-Accepted"
        "...8.O-O-Re8-9.Bg5-h6-10.Bh4"
    )

    assert name_from_eco("", first_scotch_url) == (
        "Four Knights Game Scotch Variation Accepted"
    )
    assert name_from_eco("", later_scotch_url) == (
        "Four Knights Game Scotch Variation Accepted"
    )
    assert name_from_eco(
        "",
        "https://www.chess.com/openings/"
        "Sicilian-Defense-OKelly-Venice-System...4.d4-d5-5.exd5-exd5-6.Bd3",
    ) == "Sicilian Defense OKelly Venice System"
    assert name_from_eco(
        "",
        "https://www.chess.com/openings/Queens-Pawn-Opening-1...d6",
    ) == "Queens Pawn Opening"
    assert name_from_eco(
        "",
        "https://www.chess.com/openings/Queens-Pawn-Opening-4...Nf6",
    ) == "Queens Pawn Opening"
    assert name_from_eco(
        "",
        "https://www.chess.com/openings/"
        "Caro-Kann-Defense-Advance-Short-Variation-With-4-Nf3...e6",
    ) == "Caro Kann Defense Advance Short Variation"
    assert name_from_eco(
        "", "https://www.chess.com/openings/sicilian-defense",
    ) == "Sicilian Defense"
    assert name_from_eco(
        "", "https://www.chess.com/openings/-1...d6",
    ) == "1...d6"


def test_opening_name_keeps_eco_and_empty_url_fallbacks():
    assert name_from_eco(
        "C60", "https://www.chess.com/openings/Other-Name-1.e4",
    ) == "Apertura española"
    assert name_from_eco("", "") == "Apertura sin nombre"


def test_opening_deviation_uses_exact_position_after_opening_plies(tmp_path):
    moves = [
        "e4", "c5", "Nf3", "d6", "d4", "cxd4", "Nxd4", "Nf6",
        "b3", "g6", "Ne6", "Nxe4", "Nxf8", "Kxf8",
    ]
    report = _analyze_pgn_from_san(tmp_path, moves, "Alice")

    problem = next(
        item for item in report["posiciones_problema"]
        if item["tipo"] == "desviacion_apertura"
    )
    expected_board = chess.Board()
    for san in moves[:8]:
        expected_board.push_san(san)

    assert problem["ply"] == 9
    assert problem["fen"] == expected_board.fen()
    assert chess.Board(problem["fen"]).turn == chess.WHITE
    assert len(report["partidas"][0]["posiciones_fen"]) < len(moves)


def test_opening_deviation_fen_is_before_own_deviation(tmp_path):
    report = _analyze_pgn_from_san(tmp_path, ["e4", "d5"], "Bob")

    problem = next(
        item for item in report["posiciones_problema"]
        if item["tipo"] == "desviacion_apertura"
    )
    expected_board = chess.Board()
    expected_board.push_san("e4")

    assert problem["ply"] == 2
    assert problem["fen"] == expected_board.fen()
    assert chess.Board(problem["fen"]).turn == chess.BLACK


def test_opening_deviation_fen_is_after_opponent_deviation(tmp_path):
    report = _analyze_pgn_from_san(tmp_path, ["e4", "e5"], "Alice")

    problem = next(
        item for item in report["posiciones_problema"]
        if item["tipo"] == "desviacion_apertura"
    )
    expected_board = chess.Board()
    expected_board.push_san("e4")
    expected_board.push_san("e5")

    assert problem["ply"] == 2
    assert problem["fen"] == expected_board.fen()
    assert chess.Board(problem["fen"]).turn == chess.WHITE


def test_unknown_opening_line_does_not_create_deviation_problem(tmp_path):
    report = _analyze_pgn_from_san(tmp_path, ["d4", "d5"], "Alice")

    assert not any(
        item["tipo"] == "desviacion_apertura"
        for item in report["posiciones_problema"]
    )


def test_downloader_rejects_unknown_site(tmp_path):
    from src.chess360.downloader import download_history
    from datetime import datetime

    try:
        download_history(
            "example.com",
            "alice",
            tmp_path,
            datetime(2026, 1, 1),
        )
    except ValueError as exc:
        assert "lichess.com" in str(exc)
    else:
        raise AssertionError("Se esperaba ValueError")


def test_stockfish_discovery():
    from src.chess360.engine import find_stockfish

    resolved = find_stockfish()
    assert resolved is None or resolved.endswith("stockfish")


def test_engine_problem_uses_position_before_analyzed_move(monkeypatch):
    import io
    from src.chess360 import engine as engine_module

    class FakeScore:
        def __init__(self, value):
            self.value = value

        def pov(self, player):
            return self

        def is_mate(self):
            return False

        def mate(self):
            return None

        def score(self, mate_score):
            return self.value

    class FakeEngine:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc_value, traceback):
            return False

        def analyse(self, board, limit):
            ply = board.ply()
            value = -200 if ply == 5 else 100
            move = (
                board.parse_san("Bc4")
                if ply == 4
                else next(iter(board.legal_moves))
            )
            return {"score": FakeScore(value), "pv": [move]}

    monkeypatch.setattr(
        engine_module.chess.engine.SimpleEngine,
        "popen_uci",
        lambda path: FakeEngine(),
    )
    game = chess.pgn.read_game(io.StringIO(
        "1. e4 e5 2. Nf3 Nc6 3. Bb5 a6 *"
    ))

    result = engine_module.analyze_with_stockfish(
        game,
        is_white=True,
        stockfish_path="/fake/stockfish",
        depth=1,
    )

    problem = result["posiciones_problema"][0]
    problem_board = chess.Board(problem["fen"])
    solution = chess.Move.from_uci(problem["mejor_jugada"]["uci"])
    assert problem_board.turn == chess.WHITE
    assert solution in problem_board.legal_moves
    assert problem["mejor_jugada"]["san"] == problem_board.san(solution)
    break_point_board = chess.Board(problem["fen"])
    break_point_board.push(break_point_board.parse_san("Bb5"))
    assert result["puntos_quiebre"] == [{
        "ply": 5,
        "fase": "apertura",
        "cambio_centipeones": 300.0,
        "evaluacion_peones": -2.0,
        "fen": break_point_board.fen(),
    }]


class _FakeEngineScore:
    def __init__(self, value=None, mate=None):
        self.value = value
        self.mate_distance = mate

    def pov(self, player):
        return self

    def is_mate(self):
        return self.mate_distance is not None

    def mate(self):
        return self.mate_distance

    def score(self, mate_score):
        if self.mate_distance is not None:
            return mate_score if self.mate_distance > 0 else -mate_score
        return self.value


def _analyze_with_mocked_scores(monkeypatch, pgn, scores):
    import io
    from src.chess360 import engine as engine_module

    class FakeEngine:
        def __init__(self):
            self.scores = iter(scores)

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc_value, traceback):
            return False

        def analyse(self, board, limit):
            return {
                "score": next(self.scores),
                "pv": [next(iter(board.legal_moves))],
            }

    monkeypatch.setattr(
        engine_module.chess.engine.SimpleEngine,
        "popen_uci",
        lambda path: FakeEngine(),
    )
    game = chess.pgn.read_game(io.StringIO(pgn))
    return engine_module.analyze_with_stockfish(
        game,
        is_white=True,
        stockfish_path="/fake/stockfish",
        depth=1,
    )


def _game_from_fen_with_move(fen, san):
    game = chess.pgn.Game()
    game.setup(chess.Board(fen))
    move = game.board().parse_san(san)
    game.add_variation(move)
    return game, move


def test_executed_checkmate_is_not_classified_as_a_blunder(monkeypatch):
    from src.chess360 import engine as engine_module

    fen = "3k4/7Q/1R6/8/8/8/3K4/8 w - - 0 57"
    game, move = _game_from_fen_with_move(fen, "Rb8#")

    class FakeEngine:
        def __init__(self):
            self.terminal_analyses = 0

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc_value, traceback):
            return False

        def analyse(self, board, limit):
            if board.is_checkmate():
                self.terminal_analyses += 1
                return {"score": _FakeEngineScore(mate=0), "pv": []}
            return {
                "score": _FakeEngineScore(mate=1),
                "pv": [move],
            }

    fake_engine = FakeEngine()
    monkeypatch.setattr(
        engine_module.chess.engine.SimpleEngine,
        "popen_uci",
        lambda path: fake_engine,
    )

    result = engine_module.analyze_with_stockfish(
        game, True, "/fake/stockfish", depth=1
    )

    assert result["posiciones_problema"] == []
    assert result["blunders"] == []
    assert result["acpl"] == 0.0
    assert fake_engine.terminal_analyses == 0


def test_real_stockfish_accepts_executed_checkmate_when_available():
    import pytest
    from src.chess360.engine import analyze_with_stockfish, find_stockfish

    stockfish_path = find_stockfish()
    if stockfish_path is None:
        pytest.skip("Stockfish no está disponible")

    game, _ = _game_from_fen_with_move(
        "3k4/7Q/1R6/8/8/8/3K4/8 w - - 0 57", "Rb8#"
    )
    result = analyze_with_stockfish(game, True, stockfish_path, depth=8)

    assert result["posiciones_problema"] == []
    assert result["blunders"] == []
    assert result["acpl"] == 0.0


def test_stalemate_after_decisive_advantage_is_a_blunder(monkeypatch):
    from src.chess360 import engine as engine_module

    game, move = _game_from_fen_with_move(
        "k7/8/1QK5/8/8/8/8/8 w - - 0 1", "Qc7"
    )

    class FakeEngine:
        def __init__(self):
            self.terminal_analyses = 0

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc_value, traceback):
            return False

        def analyse(self, board, limit):
            if board.is_stalemate():
                self.terminal_analyses += 1
                return {"score": _FakeEngineScore(0), "pv": []}
            return {"score": _FakeEngineScore(900), "pv": [move]}

    fake_engine = FakeEngine()
    monkeypatch.setattr(
        engine_module.chess.engine.SimpleEngine,
        "popen_uci",
        lambda path: fake_engine,
    )

    result = engine_module.analyze_with_stockfish(
        game, True, "/fake/stockfish", depth=1
    )

    assert result["posiciones_problema"][0]["tipo"] == "blunder"
    assert result["blunders"][0]["evaluacion_peones"] == 0.0
    assert result["blunders"][0]["mate_en"] is None
    assert fake_engine.terminal_analyses == 0


def test_playing_exact_best_move_has_no_false_loss(monkeypatch):
    from src.chess360 import engine as engine_module

    game, move = _game_from_fen_with_move(chess.STARTING_FEN, "e4")

    class FakeEngine:
        def __init__(self):
            self.scores = iter([600, 400])

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc_value, traceback):
            return False

        def analyse(self, board, limit):
            return {
                "score": _FakeEngineScore(next(self.scores)),
                "pv": [move],
            }

    monkeypatch.setattr(
        engine_module.chess.engine.SimpleEngine,
        "popen_uci",
        lambda path: FakeEngine(),
    )

    result = engine_module.analyze_with_stockfish(
        game, True, "/fake/stockfish", depth=1
    )

    assert result["acpl"] == 0.0
    assert result["posiciones_problema"] == []
    assert result["blunders"] == []


def test_zero_mate_score_is_not_inverted():
    from src.chess360.engine import MAX_EVAL_CP, _score_for_player

    centipawns, mate_in = _score_for_player(
        _FakeEngineScore(mate=0), chess.WHITE
    )

    assert centipawns == MAX_EVAL_CP
    assert mate_in == 0


def test_engine_phase_uses_material_for_evaluations_and_breakpoints(monkeypatch):
    from src.chess360 import engine as engine_module

    class FakeEngine:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc_value, traceback):
            return False

        def analyse(self, board, limit):
            target_plies = (4, 7) if len(board.piece_map()) == 4 else (24, 27)
            score = _FakeEngineScore(
                400 if board.ply() in target_plies else 0
            )
            played_move = played_moves.get(board.fen())
            best_move = next(
                move for move in board.legal_moves if move != played_move
            )
            return {"score": score, "pv": [best_move]}

    monkeypatch.setattr(
        engine_module.chess.engine.SimpleEngine,
        "popen_uci",
        lambda path: FakeEngine(),
    )
    endgame_board = chess.Board(None)
    endgame_board.set_piece_at(chess.A1, chess.Piece(chess.KING, chess.WHITE))
    endgame_board.set_piece_at(chess.H8, chess.Piece(chess.KING, chess.BLACK))
    endgame_board.set_piece_at(chess.B2, chess.Piece(chess.PAWN, chess.WHITE))
    endgame_board.set_piece_at(chess.G7, chess.Piece(chess.PAWN, chess.BLACK))
    short_game = _game_with_move_cycles(
        endgame_board,
        7,
        {chess.WHITE: ("Ka2", "Ka1"), chess.BLACK: ("Kh7", "Kh8")},
    )
    long_game = chess.pgn.Game()
    long_board = long_game.board()
    long_node = long_game
    for san in (
        "a3", "a6", "b3", "b6", "c3", "c6", "d3", "d6",
        "e3", "e6", "f3", "f6", "g3", "g6", "h3", "h6",
        "a4", "a5", "b4", "b5", "c4", "c5", "d4", "d5",
        "e4", "e5", "f4",
    ):
        move = long_board.parse_san(san)
        long_node = long_node.add_variation(move)
        long_board.push(move)

    played_moves = {}
    for game in (short_game, long_game):
        board = game.board()
        for node in game.mainline():
            played_moves[board.fen()] = node.move
            board.push(node.move)

    short_result = engine_module.analyze_with_stockfish(
        short_game, True, "/fake/stockfish", depth=1
    )
    long_result = engine_module.analyze_with_stockfish(
        long_game, True, "/fake/stockfish", depth=1
    )

    assert next(
        item for item in short_result["posiciones_problema"] if item["ply"] == 5
    )["fase"] == "final"
    assert next(
        item for item in short_result["puntos_quiebre"] if item["ply"] == 7
    )["fase"] == "final"
    assert next(
        item for item in long_result["posiciones_problema"] if item["ply"] == 25
    )["fase"] == "medio_juego"
    assert next(
        item for item in long_result["puntos_quiebre"] if item["ply"] == 27
    )["fase"] == "medio_juego"


def test_acpl_loss_uses_same_player_perspective():
    from src.chess360.engine import _loss_in_pawns

    assert _loss_in_pawns(40, 10) == 0.3
    assert _loss_in_pawns(40, 70) == 0.0
    assert _loss_in_pawns(850, 700) == 0.0


def test_large_advantage_wasted_is_a_blunder_and_breakpoint(monkeypatch):
    scores = [
        _FakeEngineScore(900), _FakeEngineScore(900),
        _FakeEngineScore(900), _FakeEngineScore(0),
    ]

    result = _analyze_with_mocked_scores(
        monkeypatch, "1. e4 e5 2. Nf3 Nc6 *", scores
    )

    assert result["posiciones_problema"][0]["tipo"] == "blunder"
    assert result["posiciones_problema"][0]["evaluacion_peones"] == 0.0
    assert result["puntos_quiebre"][0]["cambio_centipeones"] == 900.0


def test_forced_mate_wasted_is_a_capped_blunder(monkeypatch):
    scores = [
        _FakeEngineScore(mate=2), _FakeEngineScore(mate=2),
        _FakeEngineScore(mate=2), _FakeEngineScore(0),
    ]

    result = _analyze_with_mocked_scores(
        monkeypatch, "1. e4 e5 2. Nf3 Nc6 *", scores
    )

    problem = result["posiciones_problema"][0]
    assert problem["tipo"] == "blunder"
    assert problem["perdida_peones"] == 10.0
    assert problem["evaluacion_peones"] == 0.0
    assert problem["mate_en"] is None


def test_equal_position_falling_into_mate_is_a_capped_blunder(monkeypatch):
    scores = [
        _FakeEngineScore(0), _FakeEngineScore(0),
        _FakeEngineScore(0), _FakeEngineScore(mate=-1),
    ]

    result = _analyze_with_mocked_scores(
        monkeypatch, "1. e4 e5 2. Nf3 Nc6 *", scores
    )

    problem = result["posiciones_problema"][0]
    assert problem["tipo"] == "blunder"
    assert problem["perdida_peones"] == 10.0
    assert problem["evaluacion_peones"] == -10.0
    assert problem["mate_en"] == -1


def test_maintained_forced_mate_has_no_acpl_loss(monkeypatch):
    scores = [_FakeEngineScore(mate=2), _FakeEngineScore(mate=2)] * 5
    scores.extend([_FakeEngineScore(mate=2), _FakeEngineScore(mate=3)])

    result = _analyze_with_mocked_scores(
        monkeypatch,
        "1. e4 e5 2. Nf3 Nc6 3. Bb5 a6 4. Ba4 Nf6 "
        "5. O-O Be7 6. Re1 b5 *",
        scores,
    )

    assert result["acpl"] == 0.0
    assert result["posiciones_problema"] == []
    assert result["evaluacion_salida_apertura"]["mate_en"] == 3
    assert result["evaluacion_salida_apertura"]["evaluacion_peones"] == 10.0


def test_lost_position_recovered_has_no_loss_but_is_a_breakpoint(monkeypatch):
    scores = [
        _FakeEngineScore(-900), _FakeEngineScore(-900),
        _FakeEngineScore(-900), _FakeEngineScore(50),
    ]

    result = _analyze_with_mocked_scores(
        monkeypatch, "1. e4 e5 2. Nf3 Nc6 *", scores
    )

    assert result["acpl"] == 0.0
    assert result["posiciones_problema"] == []
    assert result["puntos_quiebre"][0]["cambio_centipeones"] == 950.0


def test_dashboard_is_generated_without_display(tmp_path):
    from src.chess360.plots import generate_dashboard

    report = {
        "usuario": "Alice",
        "partidas_totales": 2,
        "victorias": 1,
        "derrotas": 1,
        "tablas": 0,
        "por_color": {
            "Blancas": {
                "partidas": 1, "victorias": 1, "derrotas": 0, "tablas": 0,
                "victorias_pct": 100, "derrotas_pct": 0, "tablas_pct": 0,
            },
            "Negras": {
                "partidas": 1, "victorias": 0, "derrotas": 1, "tablas": 0,
                "victorias_pct": 0, "derrotas_pct": 100, "tablas_pct": 0,
            },
        },
        "por_ritmo": {
            "blitz": {
                "partidas": 2, "victorias": 1, "derrotas": 1, "tablas": 0,
                "victorias_pct": 50, "derrotas_pct": 50, "tablas_pct": 0,
            },
        },
        "evolucion_elo": [{"fecha": "2026-01-01", "elo": 1500}],
        "rendimiento_eco": [{
            "codigo": "C20", "partidas": 2, "victorias_pct": 50,
        }],
        "mapa_calor": {},
        "partidas": [],
    }
    image = generate_dashboard(report, tmp_path / "dashboard.png")
    assert image.is_file()
    assert image.stat().st_size > 0


def test_snapshot_comparison():
    from src.chess360.history import compare_snapshots, snapshot

    before = snapshot({"partidas_totales": 10, "victorias": 5, "derrotas": 4,
                       "tablas": 1, "efectividad_pct": 55}, "before")
    after = snapshot({"partidas_totales": 12, "victorias": 6, "derrotas": 5,
                      "tablas": 1, "efectividad_pct": 54}, "after")
    comparison = compare_snapshots(before, after)
    assert comparison["partidas"] == 2
    assert comparison["efectividad_puntos"] == -1


def test_compare_custom_periods_reports_score_and_rating_progress():
    from datetime import date
    from src.chess360.history import compare_periods

    report = {
        "partidas": [
            {"fecha_local": "2026-01-01T10:00:00", "resultado": "victoria",
             "elo_jugador": 1000,
             "motor": {"estado": "analizado", "acpl": 50, "blunders": [{}, {}]}},
            {"fecha_local": "2026-01-02T10:00:00", "resultado": "derrota",
             "elo_jugador": 1010,
             "motor": {"estado": "analizado", "acpl": 50, "blunders": [{}]}},
            {"fecha_local": "2026-02-01T10:00:00", "resultado": "victoria",
             "elo_jugador": 1012,
             "motor": {"estado": "analizado", "acpl": 25, "blunders": [{}]}},
            {"fecha_local": "2026-02-02T10:00:00", "resultado": "victoria",
             "elo_jugador": 1018,
             "motor": {"estado": "analizado", "acpl": 25, "blunders": []}},
        ],
    }

    result = compare_periods(
        report,
        date(2026, 1, 1),
        date(2026, 1, 31),
        date(2026, 2, 1),
        date(2026, 2, 28),
    )

    assert result["periodos"][0]["efectividad_pct"] == 50.0
    assert result["periodos"][0]["variacion_elo"] == 10
    assert result["periodos"][1]["efectividad_pct"] == 100.0
    assert result["periodos"][0]["blunders_por_partida"] == 1.5
    assert result["diferencias"]["efectividad_puntos"] == 50.0
    assert result["diferencias"]["variacion_elo_puntos"] == -4
    assert result["diferencias"]["acpl_puntos"] == -25
    assert result["diferencias"]["blunders_por_partida"] == -1


def test_merge_reports_deduplicates_games():
    from src.chess360.history import merge_reports

    game = {
        "huella": "same",
        "resultado": "victoria",
        "color": "Blancas",
        "ritmo": "blitz",
        "eco": "C50",
        "opening": "Gambito italiano",
        "entrada_final": {"categoria": "torres+peones"},
        "fecha_argentina": "2026-01-01T12:00:00",
        "elo_jugador": 1500,
        "posiciones_problema": [],
    }
    report = {
        "usuario": "Alice",
        "plataforma_principal": "chess.com",
        "partidas": [game],
    }
    merged = merge_reports([report, report])
    assert merged["partidas_totales"] == 1
    assert merged["duplicadas_omitidas"] == 1
    assert merged["por_color"]["Blancas"]["victorias_pct"] == 100.0


def test_distinct_games_with_same_opening_are_not_deduplicated(tmp_path):
    from src.chess360.history import game_fingerprint

    common_headers = (
        '[Event "Friendly"]\n'
        '[White "Alice"]\n'
        '[Black "Bob"]\n'
        '[Result "1-0"]\n'
        '[Date "2026.12.22"]\n'
    )
    shared_opening = "1. e4 e5 2. Nf3 Nc6 3. Bb5 a6 4. Ba4 Nf6 "
    first = (
        common_headers + "\n" + shared_opening
        + "5. O-O Be7 6. Re1 b5 7. Bb3 d6 8. c3 O-O 1-0\n"
    )
    second = (
        common_headers + "\n" + shared_opening
        + "5. d3 Be7 6. O-O b5 7. Bb3 d6 8. c3 O-O 1-0\n"
    )
    pgn_path = tmp_path / "different-games-same-opening.pgn"
    pgn_path.write_text(first + "\n" + second, encoding="utf-8")
    games = [
        chess.pgn.read_game(io.StringIO(record))
        for record in (first, second)
    ]

    assert game_fingerprint(games[0]) != game_fingerprint(games[1])
    assert analyze_pgn(pgn_path, "Alice")["partidas_totales"] == 2


def test_fingerprint_ignores_comments_and_normalizes_identity_headers():
    from src.chess360.history import game_fingerprint

    with_comments = (
        '[Event "Friendly"]\n[White " Alice "]\n[Black "BOB"]\n'
        '[Result "1-0"]\n[UTCDate "2026.12.22"]\n'
        '[EndTime "15:30:00 GMT+0000"]\n\n'
        '1. e4 {[%clk 0:04:59]} e5 {[%clk 0:04:58]} '
        '2. Nf3 Nc6 1-0\n'
    )
    without_comments = (
        '[Event "Friendly"]\n[White "alice"]\n[Black " Bob "]\n'
        '[Result "1-0"]\n[Date "2026.12.22"]\n'
        '[UTCTime "15:30:00"]\n\n'
        '1. e4 e5 2. Nf3 Nc6 1-0\n'
    )
    games = [
        chess.pgn.read_game(io.StringIO(record))
        for record in (with_comments, without_comments)
    ]

    assert game_fingerprint(games[0]) == game_fingerprint(games[1])


def test_fingerprint_includes_initial_fen():
    from src.chess360.history import game_fingerprint

    games = []
    for fen in (
        "4k3/8/8/8/8/8/8/4K3 w - - 0 1",
        "4k3/8/8/8/8/8/8/R3K3 w - - 0 1",
    ):
        game = chess.pgn.Game()
        game.setup(chess.Board(fen))
        board = game.board()
        node = game
        for san in ("Kd2", "Kd7"):
            move = board.parse_san(san)
            node = node.add_variation(move)
            board.push(move)
        game.headers.update({
            "White": "Alice",
            "Black": "Bob",
            "Result": "1-0",
            "Date": "2026.12.22",
        })
        games.append(game)

    assert game_fingerprint(games[0]) != game_fingerprint(games[1])


def test_fingerprint_uses_round_when_no_exact_time():
    from src.chess360.history import game_fingerprint

    games = []
    for round_number in ("1", "2"):
        game = chess.pgn.Game()
        game.headers.update({
            "White": "Alice",
            "Black": "Bob",
            "Result": "1-0",
            "Date": "2026.12.22",
            "UTCTime": "??:??:??",
            "Round": round_number,
        })
        games.append(game)

    assert game_fingerprint(games[0]) != game_fingerprint(games[1])


def test_extract_platform_game_id_from_lichess_game_id():
    from src.chess360.history import extract_platform_game_id

    game = chess.pgn.Game()
    game.headers["GameId"] = "AbCd1234"

    assert extract_platform_game_id(game) == ("lichess", "AbCd1234")


def test_extract_platform_game_id_from_lichess_url():
    from src.chess360.history import extract_platform_game_id

    game = chess.pgn.Game()
    game.headers["Site"] = "https://lichess.org/AbCd1234/black"

    assert extract_platform_game_id(game) == ("lichess", "AbCd1234")


def test_extract_platform_game_id_excludes_lichess_studies():
    from src.chess360.history import extract_platform_game_id

    for section in ("study", "broadcast", "training"):
        game = chess.pgn.Game()
        game.headers["Site"] = f"https://lichess.org/{section}/AbCd1234"
        assert extract_platform_game_id(game) == (None, None)


def test_extract_platform_game_id_from_chesscom_link():
    from src.chess360.history import extract_platform_game_id

    game = chess.pgn.Game()
    game.headers["Link"] = "https://www.chess.com/game/live/1234567890"

    assert extract_platform_game_id(game) == ("chess.com", "1234567890")


def test_extract_platform_game_id_from_chesscom_url_variants():
    from src.chess360.history import extract_platform_game_id

    for url, expected_id in (
        ("https://www.chess.com/game/daily/2345678901", "2345678901"),
        ("https://www.chess.com/live/game/3456789012", "3456789012"),
        ("https://www.chess.com/daily/game/4567890123", "4567890123"),
    ):
        game = chess.pgn.Game()
        game.headers["Site"] = url
        assert extract_platform_game_id(game) == ("chess.com", expected_id)


def test_extract_platform_game_id_for_local_pgn():
    from src.chess360.history import extract_platform_game_id

    assert extract_platform_game_id(chess.pgn.Game()) == (None, None)


def test_final_conversion_uses_only_all_detected_endgames(tmp_path):
    from src.chess360.analysis import filter_report

    report = analyze_pgn(_write_final_conversion_games(tmp_path), "Alice")
    filtered = filter_report(report, None, None, "Todos", "Todos")

    assert {
        item["categoria"]: item["partidas"]
        for item in report["finales"]
    } == {
        "torres": 1,
        "peones": 1,
        "sin_final_detectado": 1,
    }
    assert report["perfil_estilo"]["conversion_final_pct"] == 50.0
    assert report["perfil_estilo"]["finales_detectados"] == 2
    assert filtered["perfil_estilo"]["conversion_final_pct"] == 50.0
    assert filtered["perfil_estilo"]["finales_detectados"] == 2

    no_endgames = analyze_pgn(
        _write_tilt_games(
            tmp_path, [("2026.12.12", "14:00:00", "1-0")], "no-endgames.pgn",
        ),
        "Alice",
    )
    assert no_endgames["perfil_estilo"]["conversion_final_pct"] == 0.0
    assert no_endgames["perfil_estilo"]["finales_detectados"] == 0


def test_style_profile_omits_unvalidated_tactical_aggression(tmp_path):
    report = analyze_pgn(_write_final_conversion_games(tmp_path), "Alice")

    assert "agresividad_tactica" not in report["perfil_estilo"]
    assert "finales_detectados" in report["perfil_estilo"]


def test_merged_analysis_reports_include_analytics_and_export(tmp_path):
    from src.chess360.export import (
        export_endgames_csv,
        export_repertoire_csv,
        export_study_plan_csv,
        export_summary_csv,
    )
    from src.chess360.history import merge_reports

    first = analyze_pgn(
        _write_tilt_games(
            tmp_path, [("2026.12.10", "12:00:00", "1-0")], "merge-first.pgn",
        ),
        "Alice",
        timezone_name="UTC",
    )
    second = analyze_pgn(
        _write_tilt_games(
            tmp_path, [("2026.12.11", "13:00:00", "0-1")], "merge-second.pgn",
        ),
        "Alice",
        timezone_name="UTC",
    )

    merged = merge_reports([first, second])

    for key in (
        "finales", "repertorio", "mapa_calor", "por_dia", "por_franja",
        "elo_por_ritmo", "tilt", "criterio_tilt", "puntos_quiebre_motor",
        "perfil_estilo", "plan_estudio", "efectividad_blancas_pct",
        "efectividad_negras_pct", "racha_actual", "racha_max_victorias",
        "racha_max_derrotas", "efectividad_movil", "incidencias",
    ):
        assert key in merged
    assert all(
        "conversion_pct" in item and "salvacion_pct" in item
        for item in merged["finales"]
    )
    assert export_endgames_csv(merged, tmp_path / "finales.csv").is_file()
    assert export_repertoire_csv(merged, tmp_path / "repertorio.csv").is_file()
    assert export_study_plan_csv(merged, tmp_path / "estudio.csv").is_file()
    assert export_summary_csv(merged, tmp_path / "resumen.csv").is_file()


def test_missing_and_partial_elo_are_excluded_from_rating_reports(tmp_path):
    from src.chess360.analysis import filter_report
    from src.chess360.history import merge_reports

    pgn_path = tmp_path / "mixed-elo.pgn"
    games = [
        (
            '[WhiteElo "1500"]\n[BlackElo "1480"]\n'
            "[Date \"2026.01.01\"]\n"
            "1. e4 e5 2. Nf3 Nc6 1-0\n"
        ),
        (
            '[WhiteElo "1510"]\n[BlackElo "1500"]\n'
            "[Date \"2026.01.02\"]\n"
            "1. d4 d5 2. c4 e6 3. Nc3 Nf6 1-0\n"
        ),
        (
            '[WhiteElo "?"]\n[BlackElo "1600"]\n'
            "[Date \"2026.01.03\"]\n"
            "1. c4 e5 2. Nc3 Nf6 1-0\n"
        ),
        (
            '[Date "2026.01.04"]\n'
            "1. Nf3 d5 2. g3 Nf6 1-0\n"
        ),
    ]
    headers = (
        '[Event "Mixed Elo"]\n[White "Alice"]\n[Black "Bob"]\n'
        '[Result "1-0"]\n[TimeControl "300+0"]\n'
        '[UTCDate "2026.01.01"]\n[UTCTime "12:00:00"]\n'
    )
    pgn_path.write_text(
        "\n\n".join(headers + game for game in games),
        encoding="utf-8",
    )

    report = analyze_pgn(pgn_path, "Alice", timezone_name="UTC")

    assert [game["elo_jugador"] for game in report["partidas"]] == [
        1500.0, 1510.0, None, None,
    ]
    assert [item["elo"] for item in report["evolucion_elo"]] == [
        1500.0, 1510.0,
    ]
    assert report["elo"]["n"] == 2
    assert report["elo"]["promedio"] == 15.0
    assert -1 <= report["correlacion_elo_duracion"] <= 1
    assert all(
        item["elo"] not in (None, 0.0)
        for rhythm in report["elo_por_ritmo"].values()
        for item in rhythm["historial"]
    )

    legacy_zero = {
        **report["partidas"][0],
        "huella": "legacy-zero",
        "fecha_local": "2026-01-05T12:00:00",
        "elo_jugador": 0.0,
    }
    report_with_legacy_zero = {
        **report,
        "partidas": [*report["partidas"], legacy_zero],
    }
    filtered = filter_report(
        report_with_legacy_zero, None, None, "Todos", "Todos",
    )
    assert all(
        item["elo"] not in (None, 0.0)
        for rhythm in filtered["elo_por_ritmo"].values()
        for item in rhythm["historial"]
    )

    merged = merge_reports([report_with_legacy_zero])
    assert [item["elo"] for item in merged["evolucion_elo"]] == [
        1500.0, 1510.0,
    ]


def test_invalid_elo_values_are_missing(tmp_path):
    invalid_values = ["", "?", "-", "not-a-number", "0", "-100", "NaN", "inf"]
    pgn_path = tmp_path / "invalid-elo.pgn"
    pgn = []
    for index, value in enumerate(invalid_values, start=1):
        pgn.append(
            '[Event "Invalid Elo"]\n[White "Alice"]\n[Black "Bob"]\n'
            '[Result "1-0"]\n[TimeControl "300+0"]\n'
            f'[UTCDate "2026.01.{index:02}"]\n'
            f'[WhiteElo "{value}"]\n[BlackElo "1600"]\n\n'
            "1. e4 e5 1-0\n"
        )
    pgn_path.write_text("\n\n".join(pgn), encoding="utf-8")

    report = analyze_pgn(pgn_path, "Alice", timezone_name="UTC")

    assert len(report["partidas"]) == len(invalid_values)
    assert all(game["elo_jugador"] is None for game in report["partidas"])
    assert report["elo"]["n"] == 0
    assert report["evolucion_elo"] == []
    assert report["elo_por_ritmo"] == {}


def test_compare_periods_ignores_missing_and_legacy_zero_elo():
    from datetime import date
    from src.chess360.history import compare_periods

    report = {
        "partidas": [
            {"fecha_local": "2026-01-01T10:00:00", "resultado": "victoria",
             "elo_jugador": 0.0},
            {"fecha_local": "2026-01-02T10:00:00", "resultado": "victoria",
             "elo_jugador": 1300.0},
            {"fecha_local": "2026-01-03T10:00:00", "resultado": "derrota",
             "elo_jugador": None},
            {"fecha_local": "2026-01-04T10:00:00", "resultado": "tabla",
             "elo_jugador": 1320.0},
            {"fecha_local": "2026-02-01T10:00:00", "resultado": "victoria",
             "elo_jugador": 0.0},
        ],
    }

    result = compare_periods(
        report,
        date(2026, 1, 1),
        date(2026, 1, 31),
        date(2026, 2, 1),
        date(2026, 2, 28),
    )

    assert result["periodos"][0]["elo_inicial"] == 1300.0
    assert result["periodos"][0]["elo_final"] == 1320.0
    assert result["periodos"][0]["variacion_elo"] == 20.0
    assert result["periodos"][1]["elo_inicial"] is None
    assert result["periodos"][1]["variacion_elo"] is None
    assert result["diferencias"]["variacion_elo_puntos"] is None


def test_study_recommendations_and_pgn():
    from src.chess360.study import recommend_study, study_pgn

    report = {
        "posiciones_problema": [
            {
                "partida": 1,
                "tipo": "blunder",
                "ply": 30,
                "fase": "medio_juego",
                "fen": "8/8/8/8/8/8/8/K6k w - - 0 1",
                "perdida_peones": 3.2,
            },
            {
                "partida": 2,
                "tipo": "blunder",
                "ply": 32,
                "fase": "medio_juego",
                "fen": "8/8/8/8/8/8/8/K6k w - - 0 1",
                "perdida_peones": 2.8,
            },
        ],
    }
    plan = recommend_study(report)
    assert plan["resumen"]["posiciones_analizadas"] == 2
    assert plan["plan"][0]["tipo"] == "blunder"
    assert "FEN" in study_pgn(report["posiciones_problema"])


def test_streamlit_app_renders():
    from streamlit.testing.v1 import AppTest
    from pathlib import Path

    app = AppTest.from_file(
        Path(__file__).parent.parent / "app.py",
        default_timeout=20,
    ).run()
    assert not app.exception
    assert any("Chess360" in item.value for item in app.markdown)


def test_streamlit_report_sections_render(tmp_path, monkeypatch):
    from contextlib import nullcontext
    from streamlit.testing.v1 import AppTest
    from pathlib import Path
    import app as app_module

    pgn = tmp_path / "report.pgn"
    pgn.write_text(
        '[Event "Friendly"]\n[White "Alice"]\n[Black "Bob"]\n'
        '[Result "1-0"]\n[TimeControl "300+0"]\n'
        '[Date "2026.01.05"]\n[UTCDate "2026.01.05"]\n'
        '[UTCTime "14:00:00"]\n\n1. e4 e5 2. Nf3 Nc6 1-0\n',
        encoding="utf-8",
    )
    report = analyze_pgn(pgn, "Alice", timezone_name="UTC")
    app = AppTest.from_file(
        Path(__file__).parent.parent / "app.py",
        default_timeout=30,
    )
    app.session_state["chess360_report"] = report
    app.session_state["chess360_source"] = "Prueba"
    original_expander = app_module.st.expander

    def expand_style(label, *args, **kwargs):
        if label == "Espejo de estilo":
            return nullcontext()
        return original_expander(label, *args, **kwargs)

    monkeypatch.setattr(app_module.st, "expander", expand_style)
    app.run()

    assert not app.exception
    assert any("Capturas y jaques por partida" in item.value for item in app.caption)
    rendered_tab_labels = [tab.label for tab in app.tabs]
    assert rendered_tab_labels[:4] == [
        "Resumen", "Progreso", "Aperturas", "Estudio",
    ]
    assert rendered_tab_labels[-1] == "Partidas"


def test_problem_position_without_solution_does_not_fail(monkeypatch):
    from contextlib import nullcontext
    from app import _render_problem_positions
    import app

    report = {
        "posiciones_problema": [
            {
                "partida": 1,
                "tipo": "blunder",
                "fase": "medio_juego",
                "ply": 20,
                "fen": "8/8/8/8/8/8/8/K6k w - - 0 1",
                "perdida_peones": 2.0,
                "mejor_jugada": {"san": "Kb2", "uci": "a1b2"},
            },
            {
                "partida": 2,
                "tipo": "presion_reloj",
                "fase": "medio_juego",
                "ply": 22,
                "fen": "8/8/8/8/8/8/8/K6k w - - 0 1",
                "perdida_peones": 0.0,
            },
        ],
    }

    monkeypatch.setattr(app.st, "dataframe", lambda *args, **kwargs: None)
    monkeypatch.setattr(app.st, "markdown", lambda *args, **kwargs: None)
    monkeypatch.setattr(app.st, "caption", lambda *args, **kwargs: None)
    monkeypatch.setattr(app.st, "code", lambda *args, **kwargs: None)
    monkeypatch.setattr(app.st, "write", lambda *args, **kwargs: None)
    monkeypatch.setattr(app.st, "expander", lambda *args, **kwargs: nullcontext())
    monkeypatch.setattr(app, "_render_interactive_board", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        app.st,
        "selectbox",
        lambda label, options, **kwargs: (
            "Todos" if label == "Filtrar tipo" else 1
        ),
    )
    monkeypatch.setattr(app.st, "checkbox", lambda *args, **kwargs: True)

    _render_problem_positions(report)


def test_board_svg_uses_warm_chess_palette():
    from app import _board_svg

    svg = _board_svg("8/8/8/8/8/8/8/K6k w - - 0 1")
    assert "#F0D9B5" in svg
    assert "#769656" in svg


def test_study_board_accepts_only_legal_moves():
    import chess
    from app import _legal_study_move, _study_legal_destinations

    board = chess.Board()

    assert _study_legal_destinations(board)["e2"] == ["e3", "e4"]
    move = _legal_study_move(board, chess.E2, chess.E4)
    assert move == chess.Move.from_uci("e2e4")
    assert _legal_study_move(board, chess.E2, chess.E5) is None
    board.push(move)
    assert board.piece_at(chess.E4) == chess.Piece(chess.PAWN, chess.WHITE)

    promotion_board = chess.Board("7k/P7/8/8/8/8/8/7K w - - 0 1")
    assert _study_legal_destinations(promotion_board)["a7"] == ["a8"]


def test_opening_chart_shows_stacked_results_and_record_at_bar_end():
    from app import _opening_performance_chart

    figure = _opening_performance_chart([
        {
            "nombre": "Apertura A",
            "partidas": 9,
            "victorias": 4,
            "derrotas": 3,
            "tablas": 2,
            "victorias_pct": 44.44,
        },
        {
            "nombre": "Apertura B",
            "partidas": 2,
            "victorias": 1,
            "derrotas": 0,
            "tablas": 1,
            "victorias_pct": 50,
        },
    ])

    assert figure.layout.barmode == "stack"
    assert figure.layout.xaxis.title.text == "Número de partidas"
    assert [trace.marker.color for trace in figure.data[:3]] == [
        "#15803D",
        "#DC2626",
        "#94A3B8",
    ]
    assert [list(trace.x) for trace in figure.data[:3]] == [
        [1, 4],
        [0, 3],
        [1, 2],
    ]
    assert list(figure.data[3].text) == ["1W/0L/1D", "4W/3L/2D"]


def test_chesscom_gmt_endtime_and_tilt_dates(tmp_path):
    pgn = tmp_path / "games.pgn"
    pgn.write_text(
        '[Event "Live Chess"]\n'
        '[White "Alice"]\n'
        '[Black "Bob"]\n'
        '[Result "0-1"]\n'
        '[TimeControl "180+2"]\n'
        '[Date "2026.12.10"]\n'
        '[EndTime "21:24:41 GMT+0000"]\n'
        "\n"
        "1. e4 e5 0-1\n\n"
        '[Event "Live Chess"]\n'
        '[White "Alice"]\n'
        '[Black "Bob"]\n'
        '[Result "1-0"]\n'
        '[TimeControl "180+2"]\n'
        '[Date "2026.12.10"]\n'
        '[EndTime "21:25:41 GMT+0000"]\n'
        "\n"
        "1. e4 e5 1-0\n",
        encoding="utf-8",
    )
    report = analyze_pgn(pgn, "alice")
    assert report["partidas_totales"] == 2
    assert report["tilt"]["partidas"] == 1


def test_timezone_controls_local_game_date_and_time_bucket(tmp_path):
    pgn = tmp_path / "timezone.pgn"
    pgn.write_text(
        '[Event "Live Chess"]\n'
        '[White "Alice"]\n'
        '[Black "Bob"]\n'
        '[Result "1-0"]\n'
        '[TimeControl "180+2"]\n'
        '[Date "2026.01.04"]\n'
        '[UTCDate "2026.01.05"]\n'
        '[UTCTime "01:30:00"]\n'
        "\n"
        "1. e4 e5 1-0\n",
        encoding="utf-8",
    )

    report = analyze_pgn(
        pgn,
        "alice",
        timezone_name="America/Los_Angeles",
    )

    assert report["zona_horaria"] == "America/Los_Angeles"
    assert report["partidas"][0]["fecha_local"].startswith("2026-01-04T17:30:00")
    assert report["por_dia"]["Domingo"]["partidas"] == 1
    assert report["por_franja"]["Tarde (12-17h)"]["partidas"] == 1


def test_invalid_timezone_is_reported(tmp_path):
    pgn = tmp_path / "empty.pgn"
    pgn.write_text("", encoding="utf-8")

    try:
        analyze_pgn(pgn, "alice", timezone_name="Not/A_Real_Zone")
    except ValueError as exc:
        assert "Zona horaria IANA" in str(exc)
    else:
        raise AssertionError("Se esperaba un error para una zona horaria inválida")


def test_games_without_time_are_not_assigned_a_local_weekday(tmp_path):
    pgn = tmp_path / "date-only.pgn"
    pgn.write_text(
        '[Event "Daily"]\n'
        '[White "Alice"]\n'
        '[Black "Bob"]\n'
        '[Result "1-0"]\n'
        '[Date "2026.01.05"]\n'
        '[UTCDate "2026.01.05"]\n'
        "\n"
        "1. e4 e5 1-0\n",
        encoding="utf-8",
    )

    report = analyze_pgn(pgn, "alice", timezone_name="Pacific/Auckland")

    assert report["partidas"][0]["fecha_local"] is None
    assert report["partidas"][0]["fecha_pgn"] == "2026.01.05"
    assert report["por_dia"]["Sin fecha"]["partidas"] == 1
    assert report["por_franja"]["Sin hora"]["partidas"] == 1


def test_public_chesscom_profile_stats_are_normalized(monkeypatch):
    import json
    from src.chess360 import downloader

    responses = {
        "https://api.chess.com/pub/player/alice": {
            "username": "Alice",
            "name": "Alice Example",
            "url": "https://www.chess.com/member/alice",
            "country": "https://api.chess.com/pub/country/US",
        },
        "https://api.chess.com/pub/player/alice/stats": {
            "chess_blitz": {
                "last": {"rating": 1500},
                "best": {"rating": 1600},
                "record": {"win": 10, "loss": 4, "draw": 2},
            },
        },
    }
    monkeypatch.setattr(
        downloader,
        "_http_get",
        lambda url, accept="application/json": json.dumps(responses[url]).encode(),
    )

    profile = downloader.fetch_player_stats("chess.com", "Alice")

    assert profile["pais"] == "US"
    assert profile["modalidades"]["blitz"] == {
        "rating": 1500,
        "peak_rating": 1600,
        "games": 16,
        "wins": 10,
        "losses": 4,
        "draws": 2,
    }


def test_public_lichess_profile_stats_are_normalized(monkeypatch):
    import json
    from src.chess360 import downloader

    response = {
        "username": "Alice",
        "profile": {"country": "US"},
        "count": {"all": 20, "win": 10, "loss": 8, "draw": 2},
        "perfs": {
            "rapid": {"rating": 1700, "games": 12},
        },
    }
    monkeypatch.setattr(
        downloader,
        "_http_get",
        lambda url, accept="application/json": json.dumps(response).encode(),
    )

    profile = downloader.fetch_player_stats("lichess.com", "Alice")

    assert profile["record_global"]["games"] == 20
    assert profile["modalidades"]["rapida"]["rating"] == 1700
    assert profile["modalidades"]["rapida"]["games"] == 12


def test_lichess_download_date_bounds_use_selected_timezone():
    from datetime import datetime, timezone
    from src.chess360.downloader import _utc_millis

    local_midnight = datetime(2026, 1, 1)
    utc_midnight = datetime(2026, 1, 1, 8, tzinfo=timezone.utc)

    assert _utc_millis(local_midnight, "America/Los_Angeles") == str(
        int(utc_midnight.timestamp() * 1000)
    )


def test_lichess_download_includes_rated_games(monkeypatch, tmp_path):
    from urllib.parse import parse_qs, urlparse
    from src.chess360 import downloader

    pgn = b'[Event "Rated game"]\n[Result "1-0"]\n\n1. e4 1-0\n'
    requested_urls = []

    def fake_http_get(url, accept="application/json"):
        requested_urls.append(url)
        return pgn

    monkeypatch.setattr(downloader, "_http_get", fake_http_get)

    path = downloader.download_lichess("multivac", tmp_path)

    assert parse_qs(urlparse(requested_urls[0]).query).get("rated") is None
    assert path.read_bytes() == pgn


def test_lichess_empty_download_does_not_leave_an_empty_pgn(monkeypatch, tmp_path):
    from src.chess360 import downloader

    monkeypatch.setattr(downloader, "_http_get", lambda *args: b"")

    try:
        downloader.download_lichess(
            "multivac", tmp_path, since=None, until=None
        )
    except RuntimeError as exc:
        assert "rango solicitado" in str(exc)
    else:
        raise AssertionError("Se esperaba RuntimeError para una descarga vacía")

    assert list(tmp_path.glob("*.pgn")) == []


def test_chesscom_empty_download_does_not_leave_an_empty_pgn(monkeypatch, tmp_path):
    import json
    from datetime import datetime
    from src.chess360 import downloader

    archive_url = (
        "https://api.chess.com/pub/player/alice/games/archives"
    )
    archives = {
        "archives": [
            "https://api.chess.com/pub/player/alice/games/2026/1",
            "https://api.chess.com/pub/player/alice/games/2026/2",
        ]
    }

    def fake_http_get(url, accept="application/json"):
        if url == archive_url:
            return json.dumps(archives).encode()
        return b""

    monkeypatch.setattr(downloader, "_http_get", fake_http_get)

    try:
        downloader.download_chesscom(
            "alice", tmp_path, datetime(2026, 1, 1), datetime(2026, 2, 1)
        )
    except RuntimeError as exc:
        assert "no devolvió partidas" in str(exc)
    else:
        raise AssertionError("Se esperaba RuntimeError para una descarga vacía")

    assert list(tmp_path.glob("*.pgn")) == []


def test_chesscom_interruption_preserves_downloaded_games_in_partial_file(
    monkeypatch, tmp_path
):
    import json
    from datetime import datetime
    from src.chess360 import downloader

    archive_url = (
        "https://api.chess.com/pub/player/alice/games/archives"
    )
    first_month = "https://api.chess.com/pub/player/alice/games/2026/1"
    second_month = "https://api.chess.com/pub/player/alice/games/2026/2"
    first_pgn = b'[Event "January"]\n\n1. e4 e5 1-0\n'
    archives = {"archives": [first_month, second_month]}

    def fake_http_get(url, accept="application/json"):
        if url == archive_url:
            return json.dumps(archives).encode()
        if url == first_month + "/pgn":
            return first_pgn
        raise RuntimeError("fallo simulado al descargar febrero")

    monkeypatch.setattr(downloader, "_http_get", fake_http_get)

    try:
        downloader.download_chesscom(
            "alice", tmp_path, datetime(2026, 1, 1), datetime(2026, 2, 1)
        )
    except RuntimeError as exc:
        assert "corte" in str(exc).lower()
        assert "febrero" in str(exc)
        assert "_parcial.pgn" in str(exc)
    else:
        raise AssertionError("Se esperaba RuntimeError por la interrupción")

    partial_files = list(tmp_path.glob("*_parcial.pgn"))
    assert len(partial_files) == 1
    assert partial_files[0].read_bytes() == first_pgn


def test_chesscom_rejects_html_response(monkeypatch, tmp_path):
    import json
    from datetime import datetime
    from src.chess360 import downloader

    archive_url = (
        "https://api.chess.com/pub/player/alice/games/archives"
    )
    archives = {
        "archives": ["https://api.chess.com/pub/player/alice/games/2026/1"]
    }

    def fake_http_get(url, accept="application/json"):
        if url == archive_url:
            return json.dumps(archives).encode()
        return b"<!DOCTYPE html><html><body>Unexpected</body></html>"

    monkeypatch.setattr(downloader, "_http_get", fake_http_get)

    try:
        downloader.download_chesscom(
            "alice", tmp_path, datetime(2026, 1, 1), datetime(2026, 1, 1)
        )
    except RuntimeError as exc:
        assert "HTML" in str(exc)
    else:
        raise AssertionError("Se esperaba RuntimeError para una respuesta HTML")

    assert list(tmp_path.glob("*.pgn")) == []


def test_http_get_retries_transient_http_errors(monkeypatch):
    import io
    import urllib.error
    from src.chess360 import downloader

    monkeypatch.setattr(downloader.time, "sleep", lambda _: None)

    for status_code in (429, 503):
        attempts = 0

        def fake_urlopen(request, timeout):
            nonlocal attempts
            attempts += 1
            if attempts < 3:
                raise urllib.error.HTTPError(
                    request.full_url,
                    status_code,
                    "Temporary HTTP failure",
                    {},
                    None,
                )
            return io.BytesIO(b"ok")

        monkeypatch.setattr(downloader.urllib.request, "urlopen", fake_urlopen)

        assert downloader._http_get("https://example.test") == b"ok"
        assert attempts == 3


def test_http_get_retries_timeout(monkeypatch):
    import io
    from src.chess360 import downloader

    attempts = 0

    def fake_urlopen(request, timeout):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise TimeoutError("request timed out")
        return io.BytesIO(b"ok")

    monkeypatch.setattr(downloader.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(downloader.time, "sleep", lambda _: None)

    assert downloader._http_get("https://example.test") == b"ok"
    assert attempts == 2


def test_http_get_does_not_retry_not_found(monkeypatch):
    import urllib.error
    from src.chess360 import downloader

    attempts = 0

    def fake_urlopen(request, timeout):
        nonlocal attempts
        attempts += 1
        raise urllib.error.HTTPError(
            request.full_url, 404, "Not Found", {}, None
        )

    monkeypatch.setattr(downloader.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(downloader.time, "sleep", lambda _: None)

    try:
        downloader._http_get("https://example.test")
    except urllib.error.HTTPError as exc:
        assert exc.code == 404
    else:
        raise AssertionError("Se esperaba HTTPError 404")

    assert attempts == 1


def test_http_get_retries_transient_dns_failure(monkeypatch):
    import io
    import socket
    import urllib.error
    from src.chess360 import downloader

    attempts = 0

    def fake_urlopen(request, timeout):
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            raise urllib.error.URLError(
                socket.gaierror(
                    socket.EAI_AGAIN,
                    "Temporary failure in name resolution",
                )
            )
        return io.BytesIO(b"ok")

    monkeypatch.setattr(downloader.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(downloader.time, "sleep", lambda _: None)

    assert downloader._http_get("https://example.test") == b"ok"
    assert attempts == 3


def test_http_get_reports_exhausted_dns_retries_without_blame(monkeypatch):
    import socket
    import urllib.error
    from src.chess360 import downloader

    attempts = 0

    def fake_urlopen(request, timeout):
        nonlocal attempts
        attempts += 1
        raise urllib.error.URLError(
            socket.gaierror(
                socket.EAI_AGAIN,
                "Temporary failure in name resolution",
            )
        )

    monkeypatch.setattr(downloader.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(downloader.time, "sleep", lambda _: None)

    try:
        downloader._http_get("https://example.test")
    except RuntimeError as exc:
        assert "no confirma que el usuario sea inválido" in str(exc)
    else:
        raise AssertionError("Se esperaba un error al agotar los reintentos DNS")

    assert attempts == 3
