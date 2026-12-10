"""Interfaz web local de Chess360. El PGN se procesa en este equipo."""

from __future__ import annotations

import json
import os
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

os.environ.setdefault("STREAMLIT_BROWSER_GATHER_USAGE_STATS", "false")

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st
import chess
import chess.svg

from src.chess360.analysis import analyze_pgn
from src.chess360.downloader import download_history
from src.chess360.engine import find_stockfish
from src.chess360.history import compare_snapshots, merge_reports
from src.chess360.study import recommend_study


st.set_page_config(
    page_title="Chess360",
    page_icon="♟",
    layout="wide",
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
    .chess360-board {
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
    return frame.melt(
        id_vars=["Categoria"],
        value_vars=["victorias_pct", "derrotas_pct", "tablas_pct"],
        var_name="Resultado",
        value_name="Porcentaje",
    ).replace({
        "victorias_pct": "Victoria",
        "derrotas_pct": "Derrota",
        "tablas_pct": "Tablas",
    })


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
        raw_date = game.get("fecha_argentina")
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
        if game.get("elo_jugador") is None or not game.get("fecha_argentina"):
            continue
        elo_by_rhythm.setdefault(game["ritmo"], {"historial": []})[
            "historial"
        ].append({
            "fecha": game["fecha_argentina"],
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
        day = datetime.fromisoformat(game["fecha_argentina"]).strftime("%A") if game.get(
            "fecha_argentina"
        ) else "Sin fecha"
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


def _render_position(
    fen: str,
    title: str,
    move: dict[str, Any] | None = None,
    solution: dict[str, Any] | None = None,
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
    st.markdown(
        f'<div class="chess360-board">{_board_svg(fen, move)}</div>',
        unsafe_allow_html=True,
    )
    if solution:
        with st.expander("Mostrar solución sugerida"):
            st.write(
                f"Mejor jugada según Stockfish: "
                f"{solution.get('san') or solution.get('uci') or 'N/D'}"
            )
    with st.expander("Ver FEN técnico"):
        st.code(fen, language="text")


def _render_dashboard(report: dict[str, Any]) -> None:
    st.subheader("Resumen de rendimiento")
    analyzed = [
        game["motor"]["acpl"]
        for game in report.get("partidas", [])
        if game.get("motor", {}).get("estado") == "analizado"
        and game["motor"].get("acpl") is not None
    ]
    result_columns = st.columns(6)
    result_columns[0].metric("Partidas", report["partidas_totales"])
    result_columns[1].metric("Efectividad", f"{report['efectividad_pct']:.1f}%")
    result_columns[2].metric("Victorias", report["victorias"])
    result_columns[3].metric("Derrotas", report["derrotas"])
    result_columns[4].metric("Tablas", report["tablas"])
    result_columns[5].metric(
        "ACPL",
        f"{sum(analyzed) / len(analyzed):.1f}" if analyzed else "N/D",
        help="Disponible solo con análisis Stockfish.",
    )
    if report["partidas_totales"] < 10:
        st.caption("⚠️ Muestra pequeña: interpreta los porcentajes con cautela.")

    left, right = st.columns(2)
    with left:
        result_data = pd.DataFrame({
            "Resultado": ["Victorias", "Derrotas", "Tablas"],
            "Partidas": [report["victorias"], report["derrotas"], report["tablas"]],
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
            title="Resultados generales",
        )
        st.plotly_chart(_style_chart(fig), use_container_width=True)
    with right:
        frame = _outcomes_frame(report)
        if not frame.empty:
            fig = px.bar(
                frame,
                x="Categoria",
                y="Porcentaje",
                color="Resultado",
                barmode="group",
                title="Resultados por color y ritmo",
                range_y=[0, 100],
            )
            st.plotly_chart(_style_chart(fig), use_container_width=True)

    left, right = st.columns(2)
    with left:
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
    with right:
        opening_data = report.get("rendimiento_opening", [])
        if opening_data:
            opening_frame = pd.DataFrame(opening_data).sort_values(
                "partidas", ascending=False
            ).head(12)
            fig = px.bar(
                opening_frame.sort_values("victorias_pct"),
                x="victorias_pct",
                y="nombre",
                orientation="h",
                text="partidas",
                title="Top 10 aperturas por volumen",
                labels={"victorias_pct": "Victorias (%)", "nombre": "Apertura"},
            )
            fig.update_traces(
                texttemplate="%{text} partidas",
                textposition="outside",
                cliponaxis=False,
            )
            fig.update_layout(xaxis_range=[0, 110])
            st.plotly_chart(_style_chart(fig), use_container_width=True)
        else:
            st.info("No se encontraron códigos ECO en el PGN.")

    left, right = st.columns(2)
    with left:
        heatmap = report.get("mapa_calor", {})
        days = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"]
        periods = [
            "Madrugada (00-05h)",
            "Mañana (06-11h)",
            "Tarde (12-17h)",
            "Noche (18-23h)",
        ]
        values = []
        for day in days:
            row = []
            for period in periods:
                data = heatmap.get(day, {}).get(period)
                total = data.get("partidas", 0) if data else 0
                score = (
                    (data["victorias"] + 0.5 * data["tablas"]) / total * 100
                    if total else None
                )
                row.append(score)
            values.append(row)
        if any(value is not None for row in values for value in row):
            fig = go.Figure(data=go.Heatmap(
                z=values,
                x=["Madrugada", "Mañana", "Tarde", "Noche"],
                y=days,
                zmin=0,
                zmax=100,
                colorscale="RdYlGn",
                colorbar={"title": "Efectividad %"},
                hovertemplate="%{y}, %{x}: %{z:.1f}%<extra></extra>",
            ))
            fig.update_layout(title="Efectividad por día y franja")
            st.plotly_chart(_style_chart(fig), use_container_width=True)
        else:
            st.info("No hay suficientes datos de fecha/hora para el mapa.")
    with right:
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
            {"Fase": label, "Segundos promedio": sum(values) / len(values)}
            for label, values in phase_values.items() if values
        ]
        if phase_rows:
            fig = px.bar(
                pd.DataFrame(phase_rows),
                x="Fase",
                y="Segundos promedio",
                title="Tiempo consumido por fase",
            )
            st.plotly_chart(_style_chart(fig), use_container_width=True)
        else:
            st.info("No hay relojes [%clk] suficientes para medir el tiempo por fase.")


def _render_game_details(report: dict[str, Any]) -> None:
    games = report.get("partidas", [])
    frame = pd.DataFrame([
        {
            "N.º": game["numero"],
            "Fecha (Argentina)": game.get("fecha_argentina"),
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

    if games:
        selection = st.selectbox(
            "Ver posiciones FEN críticas",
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
    st.dataframe(frame, use_container_width=True, hide_index=True)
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
    _render_position(
        selected_problem["fen"],
        f"Problema · partida {selected_problem['partida']} · ply "
        f"{selected_problem['ply']}",
        solution=selected_problem.get("mejor_jugada"),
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
            "Frecuencia": item["frecuencia"],
            "Pérdida media": item.get("perdida_promedio_peones"),
            "Tema": item["titulo"],
            "Ejercicio": item["ejercicio"],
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
    st.markdown(f"**Objetivo:** {topic['objetivo']}")
    st.markdown(f"**Cómo estudiar:** {topic['ejercicio']}")
    st.markdown(f"**Consejo por fase:** {topic['indicacion_fase']}")
    positions = topic.get("posiciones", [])
    if positions:
        position_frame = pd.DataFrame(positions)
        st.dataframe(position_frame, use_container_width=True, hide_index=True)
        position = st.selectbox(
            "Posición a revisar",
            options=range(len(positions)),
            format_func=lambda index: (
                f"Partida {positions[index]['partida']} · "
                f"ply {positions[index]['ply']} · {positions[index]['tipo']}"
            ),
        )
        _render_position(
            positions[position]["fen"],
            f"Problema · partida {positions[position]['partida']} · ply "
            f"{positions[position]['ply']}",
            solution=positions[position].get("mejor_jugada"),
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
        st.header("Entrada")
        input_mode = st.radio(
            "Origen de partidas",
            ["Subir archivo PGN", "Descargar del sitio"],
        )
        st.divider()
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
            process_clicked = st.form_submit_button("Analizar PGN")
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
            process_clicked = st.form_submit_button("Descargar y analizar")

    if process_clicked:
        if not username:
            st.error("Indica un nombre de usuario.")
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
                        )
                        source_label = str(pgn_path)
                if "error" in report:
                    st.error(report["error"])
                    for incident in report.get("incidencias", []):
                        st.warning(incident)
                else:
                    st.session_state["chess360_report"] = report
                    st.session_state["chess360_source"] = source_label
            except Exception as exc:
                st.error(f"No se pudo completar el análisis: {exc}")

    report = st.session_state.get("chess360_report")
    if not report:
        st.info("Sube un PGN o indica usuario y sitio para iniciar el análisis.")
        return

    available_dates = [
        datetime.fromisoformat(game["fecha_argentina"]).date()
        for game in report.get("partidas", [])
        if game.get("fecha_argentina")
    ]
    with st.sidebar:
        st.header("Filtros del dashboard")
        if available_dates:
            date_range = st.date_input(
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
        selected_rhythm = st.selectbox(
            "Ritmo",
            rhythm_options,
            key="dashboard_rhythm",
        )
        selected_color = st.selectbox(
            "Color",
            ["Todos", "Blancas", "Negras"],
            key="dashboard_color",
        )
        st.caption(
            "Los filtros afectan el dashboard y la tabla de partidas."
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

    st.markdown(
        '<div class="chess360-header">'
        f'<div><div class="chess360-title">{report["usuario"]}</div>'
        '<div class="chess360-caption">'
        f'{report["plataforma_principal"] or "Fuente local"} · '
        f'{filtered_report["partidas_totales"]} partidas visibles'
        "</div></div>"
        f'<div class="chess360-chip">Fuente: '
        f'{st.session_state.get("chess360_source", "PGN")}</div>'
        "</div>",
        unsafe_allow_html=True,
    )

    with st.expander("Exportar y comparar", expanded=False):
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

    dashboard_tab, analysis_tab, games_tab = st.tabs(
        ["Resumen", "Análisis y estudio", "Partidas"]
    )
    with dashboard_tab:
        _render_dashboard(filtered_report)
    with analysis_tab:
        with st.expander("Aperturas y repertorio", expanded=True):
            _render_repertoire(filtered_report)
        with st.expander("Posiciones problema", expanded=False):
            _render_problem_positions(filtered_report)
        with st.expander("Plan de estudio", expanded=True):
            _render_study_plan(filtered_report)
        with st.expander("Espejo de estilo", expanded=False):
            _render_style(filtered_report)
        with st.expander("Stockfish", expanded=False):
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
