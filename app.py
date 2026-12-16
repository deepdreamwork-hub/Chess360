"""Interfaz web local de Chess360. El PGN se procesa en este equipo."""

from __future__ import annotations

import json
import os
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import available_timezones

os.environ.setdefault("STREAMLIT_BROWSER_GATHER_USAGE_STATS", "false")

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st
import chess
import chess.svg

from src.chess360.analysis import analyze_pgn
from src.chess360.chessground_component import chessground_board
from src.chess360.downloader import download_history, fetch_player_stats
from src.chess360.engine import find_stockfish
from src.chess360.history import compare_periods, compare_snapshots, merge_reports
from src.chess360.study import recommend_study


st.set_page_config(
    page_title="Chess360",
    page_icon="♟",
    layout="wide",
    initial_sidebar_state="collapsed",
)

st.markdown(
    """
    <style>
    :root {
        --chess360-bg: #F8F6F1;
        --chess360-panel: #FFFFFF;
        --chess360-muted: #475569;
        --chess360-border: #E2E8F0;
        --chess360-accent: #15803D;
    }
    .stApp { background: var(--chess360-bg); }
    [data-testid="stSidebar"] {
        background: #EAEFF5;
        border-right: 1px solid #CBD5E1;
    }
    [data-testid="stHeader"] {
        background: var(--chess360-bg);
    }
    [data-testid="stMetric"] {
        background: var(--chess360-panel);
        border: 1px solid var(--chess360-border);
        border-radius: 12px;
        padding: 14px 16px;
        box-shadow: 0 4px 14px rgba(15, 23, 42, .06);
    }
    [data-testid="stMetricLabel"] { color: var(--chess360-muted); }
    [data-testid="stMetricValue"] { color: #0F172A; }
    .chess360-header {
        display: flex;
        justify-content: space-between;
        align-items: center;
        gap: 20px;
        margin-bottom: 10px;
    }
    .chess360-title {
        font-size: 1.65rem;
        font-weight: 700;
        color: #0F172A;
        margin: 0;
    }
    .chess360-caption { color: var(--chess360-muted); margin-top: 4px; }
    .chess360-chip {
        background: #FFFFFF;
        border: 1px solid var(--chess360-border);
        border-radius: 999px;
        padding: 7px 12px;
        color: #334155;
        white-space: nowrap;
    }
    .stTabs [data-baseweb="tab-list"] {
        gap: 6px;
        border-bottom: 1px solid var(--chess360-border);
    }
    .stTabs [data-baseweb="tab"] {
        border-radius: 8px 8px 0 0;
        padding: 8px 13px;
    }
    .stTabs [aria-selected="true"] { color: var(--chess360-accent) !important; }
    .stTabs [data-baseweb="tab-highlight"] {
        background-color: var(--chess360-accent);
    }
    [data-testid="stFormSubmitButton"] button {
        background: var(--chess360-accent);
        border-color: var(--chess360-accent);
        color: #FFFFFF;
    }
    [data-testid="stFormSubmitButton"] button:hover {
        background: #166534;
        border-color: #166534;
    }
    input[type="radio"],
    input[type="checkbox"] {
        accent-color: var(--chess360-accent);
    }
    [data-testid="stRadioOption"][data-selected="true"] > div > div:first-child {
        background: var(--chess360-accent) !important;
        border-color: var(--chess360-accent) !important;
    }
    [data-testid="stFileUploaderDropzone"] {
        background: #FFFFFF;
        border: 1px dashed #94A3B8;
    }
    [data-testid="stFileUploaderDropzone"] button {
        color: #0F172A;
        border-color: #CBD5E1;
    }
    [data-testid="stTextInput"] input,
    [data-testid="stDateInput"] input {
        background: #FFFFFF;
        color: #0F172A;
    }
    .chess360-board {
        width: 62.5%;
        max-width: 525px;
        margin: 0 auto;
        background: #FFFFFF;
        border: 1px solid var(--chess360-border);
        border-radius: 14px;
        padding: 10px;
        box-shadow: 0 4px 14px rgba(15, 23, 42, .06);
    }
    .chess360-board svg { width: 100%; height: auto; }
    </style>
    """,
    unsafe_allow_html=True,
)


def _process_bytes(
    content: bytes,
    username: str,
    opening_plies: int,
    moving_window: int,
    engine_path: str | None,
    engine_depth: int,
    timezone_name: str,
) -> dict[str, Any]:
    temp_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".pgn", delete=False) as temp_file:
            temp_file.write(content)
            temp_path = temp_file.name
        return analyze_pgn(
            temp_path,
            username,
            opening_plies=opening_plies,
            moving_window=moving_window,
            stockfish_path=engine_path,
            engine_depth=engine_depth,
            timezone_name=timezone_name,
        )
    finally:
        if temp_path:
            Path(temp_path).unlink(missing_ok=True)


def _players_from_pgn(content: bytes) -> list[str]:
    import chess.pgn

    with tempfile.NamedTemporaryFile(suffix=".pgn", delete=False) as temp_file:
        temp_file.write(content)
        temp_path = temp_file.name
    try:
        players: set[str] = set()
        with open(temp_path, encoding="utf-8", errors="replace") as stream:
            while (game := chess.pgn.read_game(stream)) is not None:
                players.update([
                    (game.headers.get("White") or "").strip(),
                    (game.headers.get("Black") or "").strip(),
                ])
        return sorted(player for player in players if player)
    finally:
        Path(temp_path).unlink(missing_ok=True)


def _outcomes_frame(report: dict[str, Any]) -> pd.DataFrame:
    rows = []
    for label, collection in (
        ("Blancas", report.get("por_color", {})),
        ("Negras", report.get("por_color", {})),
    ):
        data = collection.get(label)
        if data and data.get("partidas"):
            rows.append({"Categoria": label, **data})
    for label, data in report.get("por_ritmo", {}).items():
        if data.get("partidas"):
            rows.append({"Categoria": label, **data})
    frame = pd.DataFrame(rows)
    if frame.empty:
        return frame
    frame = frame.melt(
        id_vars=["Categoria", "partidas"],
        value_vars=["victorias_pct", "derrotas_pct", "tablas_pct"],
        var_name="Resultado",
        value_name="Porcentaje",
    ).replace({
        "victorias_pct": "Victoria",
        "derrotas_pct": "Derrota",
        "tablas_pct": "Tablas",
    })
    frame["Categoria"] = frame.apply(
        lambda row: f"{row['Categoria']} (n={row['partidas']})",
        axis=1,
    )
    return frame.drop(columns=["partidas"])


def _game_local_date(game: dict[str, Any]) -> str | None:
    return game.get("fecha_local") or game.get("fecha_argentina")


def _filter_report(
    report: dict[str, Any],
    start_date: date | None,
    end_date: date | None,
    rhythm: str,
    color: str,
) -> dict[str, Any]:
    filtered = []
    for game in report.get("partidas", []):
        if rhythm != "Todos" and game.get("ritmo") != rhythm:
            continue
        if color != "Todos" and game.get("color") != color:
            continue
        raw_date = _game_local_date(game)
        if start_date is not None and not raw_date:
            continue
        if start_date is not None and raw_date:
            game_date = datetime.fromisoformat(raw_date).date()
            if game_date < start_date or game_date > end_date:
                continue
        filtered.append(game)

    wins = sum(game["resultado"] == "victoria" for game in filtered)
    losses = sum(game["resultado"] == "derrota" for game in filtered)
    draws = sum(game["resultado"] == "tabla" for game in filtered)
    total = len(filtered)

    def category_counts(field: str, values: list[str]) -> dict[str, dict[str, Any]]:
        output = {}
        for value in values:
            matches = [game for game in filtered if game.get(field) == value]
            if not matches:
                continue
            won = sum(game["resultado"] == "victoria" for game in matches)
            lost = sum(game["resultado"] == "derrota" for game in matches)
            tied = sum(game["resultado"] == "tabla" for game in matches)
            count = len(matches)
            output[value] = {
                "partidas": count,
                "victorias": won,
                "derrotas": lost,
                "tablas": tied,
                "victorias_pct": round(won / count * 100, 2),
                "derrotas_pct": round(lost / count * 100, 2),
                "tablas_pct": round(tied / count * 100, 2),
            }
        return output

    colors = category_counts("color", ["Blancas", "Negras"])
    rhythms = category_counts(
        "ritmo",
        ["bala", "blitz", "rapida", "correspondencia", "sin_tiempo"],
    )
    elo_by_rhythm: dict[str, dict[str, Any]] = {}
    for game in filtered:
        raw_date = _game_local_date(game)
        if game.get("elo_jugador") is None or not raw_date:
            continue
        elo_by_rhythm.setdefault(game["ritmo"], {"historial": []})[
            "historial"
        ].append({
            "fecha": raw_date,
            "elo": game["elo_jugador"],
            "resultado": game["resultado"],
        })
    for values in elo_by_rhythm.values():
        values["historial"].sort(key=lambda item: item["fecha"])
        values["partidas"] = len(values["historial"])

    openings: dict[str, dict[str, int]] = {}
    for game in filtered:
        name = game.get("opening") or game.get("apertura") or "Sin clasificar"
        item = openings.setdefault(
            name,
            {"partidas": 0, "victorias": 0, "derrotas": 0, "tablas": 0},
        )
        item["partidas"] += 1
        item[{
            "victoria": "victorias",
            "derrota": "derrotas",
            "tabla": "tablas",
        }[game["resultado"]]] += 1
    opening_report = []
    for name, item in openings.items():
        opening_report.append({
            "nombre": name,
            **item,
            "victorias_pct": round(item["victorias"] / item["partidas"] * 100, 2),
            "derrotas_pct": round(item["derrotas"] / item["partidas"] * 100, 2),
            "tablas_pct": round(item["tablas"] / item["partidas"] * 100, 2),
        })
    opening_report.sort(key=lambda item: item["partidas"], reverse=True)

    heatmap: dict[str, dict[str, dict[str, int]]] = {}
    for game in filtered:
        raw_date = _game_local_date(game)
        day = (
            datetime.fromisoformat(raw_date).strftime("%A")
            if raw_date and game.get("franja_horaria") != "Sin hora"
            else "Sin fecha"
        )
        day_names = {
            "Monday": "Lunes", "Tuesday": "Martes", "Wednesday": "Miércoles",
            "Thursday": "Jueves", "Friday": "Viernes", "Saturday": "Sábado",
            "Sunday": "Domingo",
        }
        day = day_names.get(day, day)
        period = game.get("franja_horaria", "Sin hora")
        bucket = heatmap.setdefault(day, {}).setdefault(
            period,
            {"partidas": 0, "victorias": 0, "derrotas": 0, "tablas": 0},
        )
        bucket["partidas"] += 1
        bucket[{
            "victoria": "victorias",
            "derrota": "derrotas",
            "tabla": "tablas",
        }[game["resultado"]]] += 1

    problem_positions = [
        item
        for game in filtered
        for item in game.get("posiciones_problema", [])
    ]
    repertoire = []
    for item in opening_report:
        repertoire.append({
            "nombre": item["nombre"],
            "partidas": item["partidas"],
            "desviaciones": [],
            "ultimas_jugadas_teoricas": [],
        })
    captures = sum(game.get("capturas", 0) for game in filtered)
    checks = sum(game.get("jaques", 0) for game in filtered)
    castled = sum(
        bool(game.get("patrones", {}).get("enroque", {}).get("ply"))
        for game in filtered
    )
    preferred_rhythm = max(
        rhythms,
        key=lambda name: rhythms[name]["partidas"],
        default="sin_tiempo",
    )
    preferred_share = (
        rhythms.get(preferred_rhythm, {}).get("partidas", 0) / total * 100
        if total else 0
    )
    filtered_report = dict(report)
    filtered_report.update({
        "partidas_totales": total,
        "victorias": wins,
        "derrotas": losses,
        "tablas": draws,
        "efectividad_pct": round((wins + 0.5 * draws) / total * 100, 2)
        if total else 0,
        "por_color": colors,
        "por_ritmo": rhythms,
        "elo_por_ritmo": elo_by_rhythm,
        "rendimiento_opening": opening_report,
        "repertorio": repertoire,
        "mapa_calor": heatmap,
        "posiciones_problema": problem_positions,
        "puntos_quiebre_motor": [
            item
            for game in filtered
            for item in game.get("motor", {}).get("puntos_quiebre", [])
        ],
        "perfil_estilo": {
            "agresividad_tactica": round(
                min(100.0, (captures + checks) / total * 10), 1
            ) if total else 0,
            "capturas_por_partida": round(captures / total, 2) if total else 0,
            "jaques_por_partida": round(checks / total, 2) if total else 0,
            "solidez_enroque_pct": round(castled / total * 100, 2) if total else 0,
            "ritmo_preferido": preferred_rhythm,
            "conversion_final_pct": round(wins / total * 100, 2) if total else 0,
            "efectividad_pct": round((wins + 0.5 * draws) / total * 100, 2)
            if total else 0,
            "preferencia_ritmo_pct": round(preferred_share, 2),
        },
        "partidas": filtered,
    })
    filtered_report["plan_estudio"] = recommend_study(filtered_report)
    return filtered_report



def _style_chart(fig: go.Figure) -> go.Figure:
    fig.update_layout(
        template="plotly_white",
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        margin={"l": 20, "r": 20, "t": 55, "b": 20},
        font={"color": "#0F172A"},
    )
    return fig


def _opening_performance_chart(opening_data: list[dict[str, Any]]) -> go.Figure:
    openings = sorted(
        opening_data,
        key=lambda item: item.get("partidas", 0),
        reverse=True,
    )[:12]
    openings.sort(key=lambda item: item.get("partidas", 0))
    names = [item["nombre"] for item in openings]
    result_series = (
        ("victorias", "Victorias", "#15803D"),
        ("derrotas", "Derrotas", "#DC2626"),
        ("tablas", "Tablas", "#94A3B8"),
    )
    figure = go.Figure()
    for key, label, color in result_series:
        figure.add_trace(go.Bar(
            name=label,
            x=[item.get(key, 0) for item in openings],
            y=names,
            orientation="h",
            marker_color=color,
            hovertemplate=f"%{{y}}<br>{label}: %{{x}} partidas<extra></extra>",
        ))

    totals = [
        item.get("victorias", 0) + item.get("derrotas", 0) + item.get("tablas", 0)
        for item in openings
    ]
    max_total = max(totals, default=0)
    padding = max(max_total * 0.025, 0.25)
    figure.add_trace(go.Scatter(
        x=[total + padding for total in totals],
        y=names,
        text=[
            f"{item.get('victorias', 0)}W/{item.get('derrotas', 0)}L/"
            f"{item.get('tablas', 0)}D"
            for item in openings
        ],
        mode="text",
        textposition="middle right",
        textfont={"color": "#0F172A", "size": 12},
        showlegend=False,
        hoverinfo="skip",
        cliponaxis=False,
    ))
    figure.update_layout(
        barmode="stack",
        title="Partidas por apertura y resultado",
        xaxis={
            "title": "Número de partidas",
            "range": [0, max_total + padding * 5],
            "rangemode": "tozero",
        },
        yaxis={
            "title": "Apertura",
            "categoryorder": "array",
            "categoryarray": names,
            "autorange": "reversed",
        },
        legend_title_text="Resultado",
    )
    return figure


def _board_svg(fen: str, last_move: dict[str, Any] | None = None) -> str:
    board = chess.Board(fen)
    move = None
    if last_move and last_move.get("uci"):
        try:
            move = chess.Move.from_uci(last_move["uci"])
        except ValueError:
            move = None
    return chess.svg.board(
        board,
        size=420,
        coordinates=True,
        lastmove=move,
        colors={
            "square light": "#F0D9B5",
            "square dark": "#769656",
            "margin": "#FFFFFF",
            "coord": "#334155",
        },
    )


def _legal_study_move(
    board: chess.Board,
    from_square: chess.Square,
    to_square: chess.Square,
) -> chess.Move | None:
    candidates = [
        move for move in board.legal_moves
        if move.from_square == from_square and move.to_square == to_square
    ]
    if not candidates:
        return None
    return next(
        (move for move in candidates if move.promotion == chess.QUEEN),
        candidates[0],
    )


def _study_legal_destinations(board: chess.Board) -> dict[str, list[str]]:
    destinations: dict[str, list[str]] = {}
    for move in board.legal_moves:
        origin = chess.square_name(move.from_square)
        destination = chess.square_name(move.to_square)
        squares = destinations.setdefault(origin, [])
        if destination not in squares:
            squares.append(destination)
    return destinations


def _render_interactive_board(fen: str, position_key: str) -> None:
    board_state_key = f"study_board_state_{position_key}"
    initial_fen_key = f"{board_state_key}_initial"
    last_move_key = f"{board_state_key}_last_move"
    handled_action_key = f"{board_state_key}_handled_action"
    initial_board = chess.Board(fen)
    position_changed = st.session_state.get(initial_fen_key) != fen
    if position_changed:
        st.session_state[board_state_key] = fen
        st.session_state[initial_fen_key] = fen
        st.session_state[last_move_key] = None
        st.session_state[handled_action_key] = None
    board = chess.Board(st.session_state[board_state_key])

    if st.button("Reiniciar posición", key=f"{board_state_key}_reset"):
        st.session_state[board_state_key] = fen
        st.session_state[last_move_key] = None
        st.rerun()

    action = chessground_board(
        fen=board.fen(),
        turn_color="white" if board.turn else "black",
        dests=_study_legal_destinations(board),
        last_move=st.session_state[last_move_key],
        check=board.is_check(),
        key=f"chessground_{position_key}",
        orientation="white" if initial_board.turn else "black",
    )
    if action is None:
        return

    action_id = action.get("id")
    if not isinstance(action_id, str):
        st.warning("Chessground devolvió una acción sin identificador.")
        return
    if position_changed:
        st.session_state[handled_action_key] = action_id
        return
    if action_id == st.session_state[handled_action_key]:
        return
    st.session_state[handled_action_key] = action_id

    origin = action.get("from")
    destination = action.get("to")
    if not isinstance(origin, str) or not isinstance(destination, str):
        st.warning("Chessground devolvió un movimiento con formato inválido.")
        return
    try:
        move = _legal_study_move(
            board,
            chess.parse_square(origin),
            chess.parse_square(destination),
        )
    except ValueError:
        move = None
    if move is None:
        st.warning("El movimiento no es legal; se conservó la posición.")
        return

    board.push(move)
    st.session_state[board_state_key] = board.fen()
    st.session_state[last_move_key] = [origin, destination]
    st.rerun()


def _solution_move(solution: Any) -> str | None:
    if not isinstance(solution, dict):
        return None
    for key in ("san", "uci"):
        move = solution.get(key)
        if isinstance(move, str) and move.strip():
            return move
    return None


def _render_position(
    fen: str,
    title: str,
    move: dict[str, Any] | None = None,
    solution: dict[str, Any] | None = None,
    interactive: bool = False,
    interaction_key: str = "position",
) -> None:
    board = chess.Board(fen)
    st.markdown(f"**{title}**")
    st.caption(
        f"Turno de {'blancas' if board.turn == chess.WHITE else 'negras'}"
        + (
            f" · Jugada registrada: {move.get('movimiento', 'N/D')}"
            if move
            else ""
        )
    )
    if interactive:
        _render_interactive_board(fen, interaction_key)
    else:
        st.markdown(
            f'<div class="chess360-board">{_board_svg(fen, move)}</div>',
            unsafe_allow_html=True,
        )
    solution_move = _solution_move(solution)
    if solution_move:
        with st.expander("Mostrar solución sugerida"):
            st.write(
                f"Mejor jugada según Stockfish: "
                f"{solution_move}"
            )
    with st.expander("Ver FEN técnico"):
        st.code(fen, language="text")


def _render_dashboard(report: dict[str, Any], section: str = "summary") -> None:
    if section == "summary":
        st.subheader("Rendimiento general")
        analyzed = [
            game["motor"]["acpl"]
            for game in report.get("partidas", [])
            if game.get("motor", {}).get("estado") == "analizado"
            and game["motor"].get("acpl") is not None
        ]
        result_columns = st.columns(4)
        result_columns[0].metric("Partidas", report["partidas_totales"])
        result_columns[1].metric(
            f"Efectividad · n={report['partidas_totales']}",
            f"{report['efectividad_pct']:.1f}%",
        )
        result_columns[2].metric(
            "Resultados",
            f"{report['victorias']}V · {report['derrotas']}D · {report['tablas']}T",
        )
        result_columns[3].metric(
            "ACPL · Stockfish",
            f"{sum(analyzed) / len(analyzed):.1f}" if analyzed else "N/D",
            help=f"Disponible en {len(analyzed)} partidas analizadas con Stockfish.",
        )
        if report["partidas_totales"] < 10:
            st.caption("Muestra pequeña: interpreta los porcentajes con cautela.")

        left, right = st.columns(2)
        with left, st.container(border=True):
            result_data = pd.DataFrame({
                "Resultado": ["Victorias", "Derrotas", "Tablas"],
                "Partidas": [
                    report["victorias"], report["derrotas"], report["tablas"],
                ],
            })
            fig = px.bar(
                result_data,
                x="Resultado",
                y="Partidas",
                color="Resultado",
                color_discrete_map={
                    "Victorias": "#16A34A",
                    "Derrotas": "#DC2626",
                    "Tablas": "#D97706",
                },
                title="Resultados por cantidad de partidas",
            )
            st.plotly_chart(_style_chart(fig), use_container_width=True)
        with right, st.container(border=True):
            frame = _outcomes_frame(report)
            if not frame.empty:
                fig = px.bar(
                    frame,
                    x="Categoria",
                    y="Porcentaje",
                    color="Resultado",
                    barmode="group",
                    title="Porcentaje por color y ritmo · volumen en etiquetas",
                    labels={
                        "Porcentaje": "Partidas (%)",
                        "Categoria": "Categoría",
                    },
                    range_y=[0, 100],
                )
                st.plotly_chart(_style_chart(fig), use_container_width=True)
        return

    if section == "openings":
        st.subheader("Aperturas más frecuentes")
        opening_data = report.get("rendimiento_opening", [])
        if not opening_data:
            st.info("No se encontraron códigos ECO en el PGN.")
            return
        fig = _opening_performance_chart(opening_data)
        st.plotly_chart(_style_chart(fig), use_container_width=True)
        return

    st.subheader("Tendencias y horarios")
    left, right = st.columns(2)
    with left, st.container(border=True):
        elo_by_rhythm = report.get("elo_por_ritmo", {})
        elo_data = [
            {"ritmo": rhythm, **item}
            for rhythm, values in elo_by_rhythm.items()
            for item in values.get("historial", [])
        ]
        if elo_data:
            elo_frame = pd.DataFrame(elo_data)
            elo_frame = elo_frame.dropna(subset=["fecha", "elo"])
            if not elo_frame.empty:
                elo_frame["fecha"] = pd.to_datetime(elo_frame["fecha"])
                elo_frame = elo_frame.sort_values("fecha")
                fig = px.line(
                    elo_frame,
                    x="fecha",
                    y="elo",
                    color="ritmo",
                    markers=True,
                    title="Evolución del Elo por ritmo",
                )
                st.plotly_chart(_style_chart(fig), use_container_width=True)
            else:
                st.info("El PGN no contiene ratings históricos utilizables.")
        else:
            st.info("El PGN no contiene ratings históricos.")
    with right, st.container(border=True):
        heatmap = report.get("mapa_calor", {})
        days = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"]
        periods = [
            "Madrugada (00-05h)",
            "Mañana (06-11h)",
            "Tarde (12-17h)",
            "Noche (18-23h)",
        ]
        values = []
        volumes = []
        for day in days:
            row = []
            volume_row = []
            for period in periods:
                data = heatmap.get(day, {}).get(period)
                total = data.get("partidas", 0) if data else 0
                score = (
                    (data["victorias"] + 0.5 * data["tablas"]) / total * 100
                    if total else None
                )
                row.append(score)
                volume_row.append(total)
            values.append(row)
            volumes.append(volume_row)
        if any(value is not None for row in values for value in row):
            fig = go.Figure(data=go.Heatmap(
                z=values,
                customdata=volumes,
                x=["Madrugada", "Mañana", "Tarde", "Noche"],
                y=days,
                zmin=0,
                zmax=100,
                colorscale="RdYlGn",
                colorbar={"title": "Efectividad %"},
                hovertemplate=(
                    "%{y}, %{x}: %{z:.1f}% · n=%{customdata}<extra></extra>"
                ),
            ))
            fig.update_layout(title="Efectividad por día y franja · hover muestra n")
            st.plotly_chart(_style_chart(fig), use_container_width=True)
        else:
            st.info("No hay suficientes datos de fecha/hora para el mapa.")

    with st.container(border=True):
        phase_values: dict[str, list[float]] = {
            "Apertura": [], "Medio juego": [], "Final": [],
        }
        source_phases = {
            "Apertura": "apertura", "Medio juego": "medio", "Final": "final",
        }
        for game in report.get("partidas", []):
            times = game.get("patrones", {}).get("tiempo_por_fase", {})
            for label, key in source_phases.items():
                average = times.get(key, {}).get("promedio_seg")
                if average is not None:
                    phase_values[label].append(average)
        phase_rows = [
            {
                "Fase": label,
                "Segundos promedio": sum(values) / len(values),
                "Partidas": len(values),
            }
            for label, values in phase_values.items() if values
        ]
        if phase_rows:
            fig = px.bar(
                pd.DataFrame(phase_rows),
                x="Fase",
                y="Segundos promedio",
                text="Partidas",
                title="Tiempo por fase · número de partidas en barras",
            )
            fig.update_traces(texttemplate="n=%{text}", textposition="outside")
            st.plotly_chart(_style_chart(fig), use_container_width=True)
        else:
            st.info("No hay relojes [%clk] suficientes para medir el tiempo por fase.")


def _render_game_details(report: dict[str, Any]) -> None:
    games = report.get("partidas", [])
    frame = pd.DataFrame([
        {
            "N.º": game["numero"],
            f"Fecha local ({report.get('zona_horaria', 'UTC')})": (
                _game_local_date(game)
                or (
                    f'{game["fecha_pgn"]} (sin hora)'
                    if game.get("fecha_pgn") else None
                )
            ),
            "Color": game["color"],
            "Resultado": game["resultado"],
            "ECO": game.get("eco"),
            "Apertura": game.get("opening") or game.get("apertura"),
            "Ritmo": game.get("ritmo"),
            "Reloj final (s)": game.get("reloj_final_seg"),
        }
        for game in games
    ])
    st.dataframe(frame, use_container_width=True, hide_index=True)

    if games and st.checkbox(
        "Mostrar tableros y posiciones (opcional)",
        value=False,
        key="show_game_positions",
    ):
        selection = st.selectbox(
            "Partida",
            options=range(len(games)),
            format_func=lambda index: (
                f"Partida {games[index]['numero']} — "
                f"{games[index]['resultado']} — ECO {games[index].get('eco') or 'N/D'}"
            ),
        )
        selected_game = games[selection]
        positions = selected_game.get("posiciones_fen", [])
        if positions:
            position = st.selectbox(
                "Posición crítica",
                options=range(len(positions)),
                format_func=lambda index: (
                    f"Ply {positions[index]['ply']} · "
                    f"{positions[index]['motivo']} · "
                    f"{positions[index]['movimiento']}"
                ),
                key=f"critical_position_{selected_game['numero']}",
            )
            selected_position = positions[position]
            _render_position(
                selected_position["fen"],
                f"Partida {selected_game['numero']} · ply {selected_position['ply']}",
                selected_position,
            )
        final_fen = selected_game.get("final", {}).get("fen")
        if final_fen:
            _render_position(
                final_fen,
                f"Posición final · partida {selected_game['numero']}",
            )


def _render_repertoire(report: dict[str, Any]) -> None:
    repertoire = report.get("repertorio", [])
    if not repertoire:
        st.info("No hay repertorio suficiente para mostrar.")
        return
    rows = []
    for item in repertoire:
        rows.append({
            "Apertura": item["nombre"],
            "Partidas": item["partidas"],
            "Última jugada teórica": (
                item["ultimas_jugadas_teoricas"][0]["jugada"]
                if item["ultimas_jugadas_teoricas"] else "N/D"
            ),
            "Desviación más frecuente": (
                item["desviaciones"][0]["jugada"]
                if item["desviaciones"] else "N/D"
            ),
        })
    st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)
    selected = st.selectbox(
        "Detalle de repertorio",
        options=range(len(repertoire)),
        format_func=lambda index: repertoire[index]["nombre"],
    )
    detail = repertoire[selected]
    left, right = st.columns(2)
    with left:
        st.write("Últimas jugadas teóricas")
        st.dataframe(
            pd.DataFrame(detail["ultimas_jugadas_teoricas"]),
            use_container_width=True,
            hide_index=True,
        )
    with right:
        st.write("Desviaciones")
        st.dataframe(
            pd.DataFrame(detail["desviaciones"]),
            use_container_width=True,
            hide_index=True,
        )


def _render_problem_positions(report: dict[str, Any]) -> None:
    problems = report.get("posiciones_problema", [])
    if not problems:
        st.info("No se encontraron posiciones problema.")
        return
    frame = pd.DataFrame(problems)
    summary_columns = [
        column for column in (
            "partida", "tipo", "fase", "ply", "perdida_peones",
        )
        if column in frame
    ]
    st.dataframe(
        frame[summary_columns],
        use_container_width=True,
        hide_index=True,
    )
    types = sorted(frame["tipo"].dropna().unique())
    selected_type = st.selectbox("Filtrar tipo", ["Todos", *types])
    if selected_type != "Todos":
        frame = frame[frame["tipo"] == selected_type]
    selected = st.selectbox(
        "Posición",
        options=range(len(frame)),
        format_func=lambda index: (
            f"Partida {frame.iloc[index]['partida']} · "
            f"{frame.iloc[index]['tipo']} · ply {frame.iloc[index]['ply']}"
        ),
    )
    selected_problem = frame.iloc[selected]
    if st.checkbox(
        "Mostrar tablero de la posición seleccionada",
        value=False,
        key="show_problem_board",
    ):
        solution = selected_problem.get("mejor_jugada")
        if not _solution_move(solution):
            solution = None
        _render_position(
            selected_problem["fen"],
            f"Problema · partida {selected_problem['partida']} · ply "
            f"{selected_problem['ply']}",
            solution=solution,
            interactive=True,
            interaction_key=(
                f"problem_{selected_problem['partida']}_{selected_problem['ply']}"
            ),
        )


def _render_style(report: dict[str, Any]) -> None:
    style = report.get("perfil_estilo", {})
    if not style:
        st.info("No hay perfil de estilo disponible.")
        return
    preferred = style.get("ritmo_preferido", "sin_tiempo")
    preferred_share = report.get("por_ritmo", {}).get(preferred, {}).get("partidas", 0)
    preferred_share = (
        preferred_share / report["partidas_totales"] * 100
        if report["partidas_totales"] else 0
    )
    categories = [
        "Agresividad",
        "Solidez",
        "Conversión final",
        "Efectividad",
        "Ritmo preferido",
    ]
    values = [
        style.get("agresividad_tactica", 0),
        style.get("solidez_enroque_pct", 0),
        style.get("conversion_final_pct", 0),
        style.get("efectividad_pct", 0),
        preferred_share,
    ]
    fig = go.Figure(go.Scatterpolar(
        r=values + values[:1],
        theta=categories + categories[:1],
        fill="toself",
        name="Perfil Chess360",
    ))
    fig.update_layout(
        polar={"radialaxis": {"visible": True, "range": [0, 100]}},
        title="Espejo de estilo",
    )
    st.plotly_chart(_style_chart(fig), use_container_width=True)
    st.metric("Ritmo preferido", preferred)
    st.metric("Capturas por partida", style.get("capturas_por_partida", 0))
    st.metric("Jaques por partida", style.get("jaques_por_partida", 0))


def _render_comparison(previous: dict[str, Any], current: dict[str, Any]) -> None:
    comparison = compare_snapshots(
        previous.get("snapshot", previous),
        current.get("snapshot", current),
    )
    st.subheader("Comparativa con informe anterior")
    columns = st.columns(4)
    columns[0].metric(
        "Cambio de efectividad",
        f"{comparison['efectividad_puntos']:+.2f} pp",
    )
    columns[1].metric("Partidas nuevas", comparison["partidas"])
    columns[2].metric("Victorias nuevas", comparison["victorias"])
    columns[3].metric("Derrotas nuevas", comparison["derrotas"])


def _render_period_comparison(
    report: dict[str, Any],
    available_dates: list[date],
) -> None:
    if not available_dates:
        st.info("Se necesitan fechas válidas en el PGN para comparar períodos.")
        return

    first_date = min(available_dates)
    last_date = max(available_dates)
    midpoint = first_date + (last_date - first_date) // 2
    second_start = min(midpoint + timedelta(days=1), last_date)
    with st.expander("Comparar dos períodos", expanded=False):
        first_column, second_column = st.columns(2)
        first_range = first_column.date_input(
            "Período A",
            value=(first_date, midpoint),
            key="compare_period_a",
        )
        second_range = second_column.date_input(
            "Período B",
            value=(second_start, last_date),
            key="compare_period_b",
        )
        if len(first_range) != 2 or len(second_range) != 2:
            st.info("Selecciona la fecha inicial y final de ambos períodos.")
            return

        try:
            comparison = compare_periods(
                report,
                first_range[0],
                first_range[1],
                second_range[0],
                second_range[1],
            )
        except ValueError as exc:
            st.error(str(exc))
            return
        first, second = comparison["periodos"]
        differences = comparison["diferencias"]
        rows = [
            {
                "Métrica": "Partidas",
                "Período A": first["partidas"],
                "Período B": second["partidas"],
                "Cambio (B - A)": differences["partidas"],
            },
            {
                "Métrica": "Victorias / derrotas / tablas",
                "Período A": f'{first["victorias"]} / {first["derrotas"]} / {first["tablas"]}',
                "Período B": f'{second["victorias"]} / {second["derrotas"]} / {second["tablas"]}',
                "Cambio (B - A)": (
                    f'{differences["victorias"]:+} / '
                    f'{differences["derrotas"]:+} / {differences["tablas"]:+}'
                ),
            },
            {
                "Métrica": "Efectividad",
                "Período A": f'{first["efectividad_pct"]:.2f}%',
                "Período B": f'{second["efectividad_pct"]:.2f}%',
                "Cambio (B - A)": f'{differences["efectividad_puntos"]:+.2f} pp',
            },
            {
                "Métrica": "Variación de Elo dentro del período",
                "Período A": (
                    f'{first["variacion_elo"]:+}'
                    if first["variacion_elo"] is not None else "N/D"
                ),
                "Período B": (
                    f'{second["variacion_elo"]:+}'
                    if second["variacion_elo"] is not None else "N/D"
                ),
                "Cambio (B - A)": (
                    f'{differences["variacion_elo_puntos"]:+}'
                    if differences["variacion_elo_puntos"] is not None else "N/D"
                ),
            },
            {
                "Métrica": "ACPL promedio (Stockfish)",
                "Período A": (
                    first["acpl_promedio"]
                    if first["acpl_promedio"] is not None else "N/D"
                ),
                "Período B": (
                    second["acpl_promedio"]
                    if second["acpl_promedio"] is not None else "N/D"
                ),
                "Cambio (B - A)": (
                    differences["acpl_puntos"]
                    if differences["acpl_puntos"] is not None else "N/D"
                ),
            },
            {
                "Métrica": "Blunders por partida (Stockfish)",
                "Período A": (
                    first["blunders_por_partida"]
                    if first["blunders_por_partida"] is not None else "N/D"
                ),
                "Período B": (
                    second["blunders_por_partida"]
                    if second["blunders_por_partida"] is not None else "N/D"
                ),
                "Cambio (B - A)": (
                    differences["blunders_por_partida"]
                    if differences["blunders_por_partida"] is not None else "N/D"
                ),
            },
        ]
        comparison_frame = pd.DataFrame(rows).astype(str)
        st.dataframe(comparison_frame, use_container_width=True, hide_index=True)
        st.caption(
            "Las fechas corresponden a la zona horaria del informe. "
            "La variación de Elo requiere dos o más ratings; las métricas de "
            "errores requieren análisis Stockfish en ambos períodos."
        )


def _render_external_profile(report: dict[str, Any]) -> None:
    profile = report.get("perfil_externo")
    if not profile:
        return
    with st.expander("Perfil y estadísticas públicas", expanded=False):
        st.markdown(
            f"**{profile.get('nombre') or profile['usuario']}** · "
            f"[Ver perfil]({profile['url']})"
        )
        st.caption(
            f"{profile['plataforma']} · País publicado: {profile.get('pais') or 'No disponible'}"
        )
        modalities = profile.get("modalidades", {})
        if modalities:
            rows = []
            for name, stats in modalities.items():
                rows.append({
                    "Modalidad": name,
                    "Rating actual": stats.get("rating"),
                    "Rating máximo": stats.get("peak_rating"),
                    "Partidas": stats.get("games"),
                    "Victorias": stats.get("wins"),
                    "Derrotas": stats.get("losses"),
                    "Tablas": stats.get("draws"),
                })
            frame = pd.DataFrame(rows)
            frame = frame.dropna(axis="columns", how="all")
            st.dataframe(frame, use_container_width=True, hide_index=True)
        record = profile.get("record_global")
        if record:
            st.caption(
                "Récord global Lichess: "
                f'{record.get("wins", 0)}V / {record.get("losses", 0)}D / '
                f'{record.get("draws", 0)}T en {record.get("games", 0)} partidas.'
            )


def _render_study_plan(report: dict[str, Any]) -> None:
    plan = report.get("plan_estudio", {})
    summary = plan.get("resumen", {})
    if not plan.get("plan"):
        st.info("No hay posiciones problema suficientes para crear un plan.")
        return
    columns = st.columns(3)
    columns[0].metric("Posiciones analizadas", summary.get("posiciones_analizadas", 0))
    columns[1].metric("Temas prioritarios", summary.get("temas_prioritarios", 0))
    columns[2].metric(
        "Tiempo estimado",
        f"{summary.get('duracion_estimada_min', 0)} min",
    )
    frame = pd.DataFrame([
        {
            "Prioridad": item["prioridad"],
            "Tipo": item["tipo"],
            "Fase": item["fase"],
            "Tema": item["titulo"],
            "Frecuencia": item["frecuencia"],
            "Duración": f"{item['duracion_min']} min",
        }
        for item in plan["plan"]
    ])
    st.dataframe(frame, use_container_width=True, hide_index=True)
    selected = st.selectbox(
        "Revisar tema",
        options=range(len(plan["plan"])),
        format_func=lambda index: (
            f"{plan['plan'][index]['titulo']} — "
            f"{plan['plan'][index]['fase']}"
        ),
    )
    topic = plan["plan"][selected]
    if st.checkbox(
        "Mostrar ejercicios y posiciones de este tema",
        value=False,
        key=f"show_study_topic_{selected}",
    ):
        st.markdown(f"**Objetivo:** {topic['objetivo']}")
        st.markdown(f"**Cómo estudiar:** {topic['ejercicio']}")
        st.markdown(f"**Consejo por fase:** {topic['indicacion_fase']}")
        positions = topic.get("posiciones", [])
        if positions:
            position_frame = pd.DataFrame(positions)
            summary_columns = [
                column for column in (
                    "partida", "tipo", "ply",
                )
                if column in position_frame
            ]
            st.dataframe(
                position_frame[summary_columns],
                use_container_width=True,
                hide_index=True,
            )
            position = st.selectbox(
                "Posición a revisar",
                options=range(len(positions)),
                format_func=lambda index: (
                    f"Partida {positions[index]['partida']} · "
                    f"ply {positions[index]['ply']} · {positions[index]['tipo']}"
                ),
            )
            if st.checkbox(
                "Mostrar tablero de la posición a revisar",
                value=False,
                key=f"show_study_board_{selected}",
            ):
                _render_position(
                    positions[position]["fen"],
                    f"Problema · partida {positions[position]['partida']} · ply "
                    f"{positions[position]['ply']}",
                    solution=positions[position].get("mejor_jugada"),
                    interactive=True,
                    interaction_key=(
                        f"study_{positions[position]['partida']}_"
                        f"{positions[position]['ply']}"
                    ),
                )

    from src.chess360.study import study_pgn

    pgn_bytes = study_pgn(report.get("posiciones_problema", [])).encode("utf-8")
    st.download_button(
        "Descargar PGN de problemas",
        data=pgn_bytes,
        file_name=f"chess360_{report['usuario']}_problemas.pgn",
        mime="application/x-chess-pgn",
    )


def main() -> None:
    st.markdown(
        '<div class="chess360-title">♟ Chess360</div>'
        '<div class="chess360-caption">'
        "Análisis local, privado y reproducible"
        "</div>",
        unsafe_allow_html=True,
    )

    with st.sidebar:
        st.header("Análisis avanzado")
        with st.expander("Ajustes avanzados", expanded=False):
            opening_plies = st.number_input(
                "Ply para secuencia de apertura",
                min_value=1,
                max_value=20,
                value=4,
            )
            moving_window = st.number_input(
                "Ventana de efectividad móvil",
                min_value=1,
                max_value=100,
                value=10,
            )
            use_engine = st.checkbox(
                "Analizar con Stockfish",
                help="Puede demorar considerablemente. El motor analiza cada partida.",
            )
        engine_path: str | None = None
        engine_depth = 12
        if use_engine:
            detected = find_stockfish()
            engine_path = st.text_input(
                "Ruta de Stockfish",
                value=detected or "",
                placeholder="/usr/games/stockfish",
            ).strip()
            engine_depth = st.slider("Profundidad del motor", 6, 20, 10)

    st.subheader("Nueva revisión")
    input_mode = st.radio(
        "Origen de partidas",
        ["Subir archivo PGN", "Descargar del sitio"],
        horizontal=True,
    )
    timezone_options = [
        "Selecciona una zona horaria",
        *sorted(available_timezones()),
    ]
    with st.container(border=True):
        timezone_column, profile_column = st.columns([1.2, 1])
        timezone_name = timezone_column.selectbox(
            "Zona horaria del jugador",
            timezone_options,
            help="Se usa para convertir la hora UTC del PGN y calcular día y franja.",
        )
        fetch_public_stats = profile_column.checkbox(
            "Consultar perfil y estadísticas públicas",
            value=False,
            help="Consulta la API pública; el PGN no se envía a la plataforma.",
        )
        profile_column.caption("Los PGN se procesan en este equipo.")

    content: bytes | None = None
    uploaded_files = []
    username = ""
    process_clicked = False

    if input_mode == "Subir archivo PGN":
        with st.form("upload_form"):
            uploaded_files = st.file_uploader(
                "Selecciona uno o varios archivos .pgn",
                type=["pgn"],
                accept_multiple_files=True,
            )
            username = st.text_input("Tu nombre de usuario").strip()
            process_clicked = st.form_submit_button(
                "Analizar PGN",
                type="primary",
            )
        if process_clicked and uploaded_files:
            content = uploaded_files[0].getvalue()
            if username:
                for uploaded in uploaded_files:
                    detected_players = _players_from_pgn(uploaded.getvalue())
                    if username.lower() not in {
                        player.lower() for player in detected_players
                    }:
                        st.warning(
                            f"'{username}' no aparece en {uploaded.name}. "
                            f"Jugadores detectados: {', '.join(detected_players)}."
                        )
    else:
        with st.form("download_form"):
            username = st.text_input("Usuario de la plataforma").strip()
            site = st.selectbox("Sitio", ["lichess.com", "chess.com"])
            default_until = date.today()
            default_since = default_until - timedelta(days=365)
            date_range = st.date_input(
                "Rango de fechas",
                value=(default_since, default_until),
            )
            process_clicked = st.form_submit_button(
                "Descargar y analizar",
                type="primary",
            )

    if process_clicked:
        if not username:
            st.error("Indica un nombre de usuario.")
        elif timezone_name == "Selecciona una zona horaria":
            st.error("Selecciona la zona horaria del jugador antes de analizar.")
        elif use_engine and not engine_path:
            st.error("Indica una ruta válida al ejecutable Stockfish.")
        else:
            try:
                with st.spinner("Procesando PGN localmente..."):
                    if input_mode == "Descargar del sitio":
                        if len(date_range) != 2:
                            raise ValueError("Selecciona una fecha inicial y una final.")
                        start_date, end_date = date_range
                        pgn_path = download_history(
                            site,
                            username,
                            "data/pgn",
                            datetime.combine(start_date, datetime.min.time()),
                            datetime.combine(end_date, datetime.max.time()),
                            timezone_name,
                        )
                        content = pgn_path.read_bytes()
                    if input_mode == "Subir archivo PGN" and not uploaded_files:
                        raise ValueError("El archivo PGN está vacío o no fue seleccionado.")
                    if input_mode == "Subir archivo PGN":
                        reports = [
                            _process_bytes(
                                uploaded.getvalue(),
                                username,
                                int(opening_plies),
                                int(moving_window),
                                engine_path if use_engine else None,
                                int(engine_depth),
                                timezone_name,
                            )
                            for uploaded in uploaded_files
                        ]
                        errors = [item for item in reports if "error" in item]
                        if errors:
                            raise ValueError(errors[0]["error"])
                        report = (
                            merge_reports(reports)
                            if len(reports) > 1
                            else reports[0]
                        )
                        source_label = ", ".join(
                            uploaded.name for uploaded in uploaded_files
                        )
                    else:
                        if not content:
                            raise ValueError("La descarga no devolvió contenido PGN.")
                        report = _process_bytes(
                            content,
                            username,
                            int(opening_plies),
                            int(moving_window),
                            engine_path if use_engine else None,
                            int(engine_depth),
                            timezone_name,
                        )
                        source_label = str(pgn_path)
                    profile_error = None
                    if fetch_public_stats and "error" not in report:
                        platform_name = (
                            site if input_mode == "Descargar del sitio"
                            else report.get("plataforma_principal")
                        )
                        if platform_name not in {"chess.com", "lichess", "lichess.com"}:
                            profile_error = (
                                "No se pudo identificar Chess.com o Lichess en la fuente "
                                "de partidas; no se consultó el perfil externo."
                            )
                        else:
                            try:
                                report["perfil_externo"] = fetch_player_stats(
                                    platform_name, username
                                )
                            except (RuntimeError, ValueError) as exc:
                                profile_error = f"No se pudo consultar el perfil externo: {exc}"
                if "error" in report:
                    st.error(report["error"])
                    for incident in report.get("incidencias", []):
                        st.warning(incident)
                else:
                    st.session_state["chess360_report"] = report
                    st.session_state["chess360_source"] = source_label
                    st.session_state["chess360_profile_error"] = profile_error
                    if profile_error:
                        st.warning(profile_error)
            except Exception as exc:
                st.error(f"No se pudo completar el análisis: {exc}")

    report = st.session_state.get("chess360_report")
    if not report:
        st.info("Sube un PGN o indica usuario y sitio para iniciar el análisis.")
        return

    available_dates = [
        datetime.fromisoformat(local_date).date()
        for game in report.get("partidas", [])
        if (local_date := _game_local_date(game))
    ]
    games_without_local_time = sum(
        bool(game.get("fecha_pgn")) and not _game_local_date(game)
        for game in report.get("partidas", [])
    )
    st.markdown(
        '<div class="chess360-header">'
        f'<div><div class="chess360-title">{report["usuario"]}</div>'
        '<div class="chess360-caption">'
        f'{report["plataforma_principal"] or "Fuente local"} · '
        f'{report["partidas_totales"]} partidas · '
        f'Zona horaria: {report.get("zona_horaria", "UTC")}'
        "</div></div>"
        f'<div class="chess360-chip">Fuente: '
        f'{st.session_state.get("chess360_source", "PGN")}</div>'
        "</div>",
        unsafe_allow_html=True,
    )
    with st.expander("Filtros", expanded=False):
        filter_columns = st.columns(3)
        if available_dates:
            date_range = filter_columns[0].date_input(
                "Periodo",
                value=(min(available_dates), max(available_dates)),
                key="dashboard_dates",
            )
        else:
            date_range = (None, None)
        rhythm_options = ["Todos"] + sorted({
            game.get("ritmo", "sin_tiempo")
            for game in report.get("partidas", [])
        })
        selected_rhythm = filter_columns[1].selectbox(
            "Ritmo",
            rhythm_options,
            key="dashboard_rhythm",
        )
        selected_color = filter_columns[2].selectbox(
            "Color",
            ["Todos", "Blancas", "Negras"],
            key="dashboard_color",
        )
    if len(date_range) == 2:
        filter_start, filter_end = date_range
    else:
        filter_start = filter_end = None
    filtered_report = _filter_report(
        report,
        filter_start,
        filter_end,
        selected_rhythm,
        selected_color,
    )

    active_filters = [f"ritmo: {selected_rhythm}", f"color: {selected_color}"]
    if filter_start is not None and filter_end is not None:
        active_filters.insert(
            0,
            f"período: {filter_start.isoformat()} a {filter_end.isoformat()}",
        )
    st.caption(
        f"Mostrando {filtered_report['partidas_totales']} de "
        f"{report['partidas_totales']} partidas · "
        + "Filtros activos: "
        + " · ".join(active_filters)
    )
    st.caption(
        "Los filtros afectan todas las pestañas analíticas; comparación, perfil "
        "y exportaciones usan el informe completo."
    )
    if games_without_local_time:
        st.caption(
            f"{games_without_local_time} partidas sin hora exacta se mantienen "
            "en los totales, pero no se asignan a un día local ni a un período."
        )

    dashboard_tab, progress_tab, openings_tab, study_tab, games_tab = st.tabs(
        ["Resumen", "Progreso", "Aperturas", "Estudio", "Partidas"]
    )
    with dashboard_tab:
        _render_dashboard(filtered_report, "summary")
        _render_external_profile(report)
        if st.session_state.get("chess360_profile_error"):
            st.warning(st.session_state["chess360_profile_error"])
        with st.expander("Espejo de estilo", expanded=False):
            _render_style(filtered_report)
        with st.expander("Exportar informe y comparar snapshots", expanded=False):
            json_bytes = json.dumps(
                report, ensure_ascii=False, indent=2
            ).encode("utf-8")
            st.download_button(
                "Descargar informe JSON",
                data=json_bytes,
                file_name=f"chess360_{report['usuario']}.json",
                mime="application/json",
            )
            previous_file = st.file_uploader(
                "Comparar con un informe JSON anterior",
                type=["json"],
                key="previous_report",
            )
            if previous_file:
                try:
                    _render_comparison(json.load(previous_file), report)
                except Exception as exc:
                    st.error(f"No se pudo leer el informe anterior: {exc}")
    with progress_tab:
        _render_dashboard(filtered_report, "progress")
        _render_period_comparison(report, available_dates)
    with openings_tab:
        _render_dashboard(filtered_report, "openings")
        _render_repertoire(filtered_report)
    with study_tab:
        study_plan_tab, problems_tab, engine_tab = st.tabs(
            ["Plan de estudio", "Posiciones problema", "Stockfish"]
        )
        with study_plan_tab:
            _render_study_plan(filtered_report)
        with problems_tab:
            _render_problem_positions(filtered_report)
        with engine_tab:
            analyzed = [
                (game["numero"], game["motor"])
                for game in filtered_report.get("partidas", [])
                if game.get("motor", {}).get("estado") == "analizado"
            ]
            if not analyzed:
                st.info("Este informe no contiene análisis de Stockfish.")
            else:
                engine_frame = pd.DataFrame([
                    {
                        "Partida": number,
                        "ACPL": data.get("acpl"),
                        "Blunders": len(data.get("blunders", [])),
                        "Puntos de quiebre": len(data.get("puntos_quiebre", [])),
                    }
                    for number, data in analyzed
                ])
                st.metric(
                    "ACPL promedio",
                    f"{engine_frame['ACPL'].dropna().mean():.2f}"
                    if engine_frame["ACPL"].notna().any() else "N/D",
                    help=f"Calculado sobre {engine_frame['ACPL'].notna().sum()} partidas.",
                )
                fig = px.scatter(
                    engine_frame,
                    x="Partida",
                    y="ACPL",
                    color="Blunders",
                    title="ACPL por partida",
                )
                st.plotly_chart(_style_chart(fig), use_container_width=True)
                st.dataframe(
                    engine_frame,
                    use_container_width=True,
                    hide_index=True,
                )
    with games_tab:
        _render_game_details(filtered_report)


if __name__ == "__main__":
    main()
