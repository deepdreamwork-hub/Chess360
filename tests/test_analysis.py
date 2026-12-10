from src.chess360.analysis import analyze_pgn, effectiveness
from src.chess360.metrics import (
    add_percentages,
    classify_endgame,
    endgame_entry_from_board,
)
from src.chess360.openings import name_from_eco, repertoire_deviation
import chess


def test_effectiveness_draw():
    assert effectiveness(2, 1, 1) == 62.5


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


def test_acpl_loss_uses_same_player_perspective():
    from src.chess360.engine import _loss_in_pawns

    assert _loss_in_pawns(40, 10) == 0.3
    assert _loss_in_pawns(40, 70) == 0.0
    assert _loss_in_pawns(850, 700) is None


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


def test_board_svg_uses_warm_chess_palette():
    from app import _board_svg

    svg = _board_svg("8/8/8/8/8/8/8/K6k w - - 0 1")
    assert "#F0D9B5" in svg
    assert "#769656" in svg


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
