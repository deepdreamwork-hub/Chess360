"""Streamlit wrapper for the locally bundled Chessground component."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import streamlit.components.v1 as components


_COMPONENT = components.declare_component(
    "chess360_chessground",
    path=str(Path(__file__).parent / "components" / "chessground"),
)


def chessground_board(
    *,
    fen: str,
    turn_color: str,
    dests: dict[str, list[str]],
    last_move: list[str] | None,
    check: bool,
    key: str,
    orientation: str = "white",
) -> dict[str, Any] | None:
    return _COMPONENT(
        fen=fen,
        orientation=orientation,
        turnColor=turn_color,
        dests=dests,
        lastMove=last_move,
        check=check,
        key=key,
        default=None,
    )
