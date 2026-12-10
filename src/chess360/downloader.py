"""Descarga automatica de historiales PGN."""

from __future__ import annotations

import json
import re
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path


def _safe_username(username: str) -> str:
    safe = re.sub(r"[^A-Za-z0-9_-]", "_", username.strip())
    if not safe:
        raise ValueError("El nombre de usuario no puede estar vacio")
    return safe


def _http_get(url: str, accept: str = "application/json") -> bytes:
    request = urllib.request.Request(
        url,
        headers={
            "Accept": accept,
            "User-Agent": "Chess360/1.0 (+local chess analysis)",
        },
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        return response.read()


def _months_from(start: datetime, end: datetime) -> list[tuple[int, int]]:
    months = []
    cursor = datetime(start.year, start.month, 1)
    final = datetime(end.year, end.month, 1)
    while cursor <= final:
        months.append((cursor.year, cursor.month))
        if cursor.month == 12:
            cursor = datetime(cursor.year + 1, 1, 1)
        else:
            cursor = datetime(cursor.year, cursor.month + 1, 1)
    return months


def download_lichess(
    username: str,
    destination: str | Path,
    since: datetime | None = None,
    until: datetime | None = None,
) -> Path:
    username = _safe_username(username)
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    output = destination / f"lichess_{username}_{stamp}.pgn"

    params = {
        "rated": "false",
        "perfType": "ultraBullet,bullet,blitz,rapid,classical",
        "clocks": "true",
        "evals": "true",
        "opening": "true",
        "moves": "true",
    }
    if since is not None:
        params["since"] = str(int(since.timestamp() * 1000))
    if until is not None:
        params["until"] = str(int(until.timestamp() * 1000))
    url = (
        f"https://lichess.org/api/games/user/{urllib.parse.quote(username)}?"
        + urllib.parse.urlencode(params)
    )
    try:
        content = _http_get(url, "application/x-chess-pgn")
    except Exception as exc:
        raise RuntimeError(f"No se pudo descargar Lichess para '{username}': {exc}") from exc

    if content.lstrip().startswith(b"<!DOCTYPE") or content.lstrip().startswith(b"<html"):
        raise RuntimeError(
            "Lichess devolvio una pagina HTML en vez de PGN; "
            "verifica usuario, conexion o restricciones del endpoint"
        )
    output.write_bytes(content)
    if not content.strip():
        raise RuntimeError(f"Lichess no devolvio partidas para '{username}'")
    return output


def download_chesscom(
    username: str,
    destination: str | Path,
    since: datetime,
    until: datetime,
) -> Path:
    username = _safe_username(username)
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    output = destination / f"chesscom_{username}_{stamp}.pgn"

    archive_url = (
        "https://api.chess.com/pub/player/"
        f"{urllib.parse.quote(username.lower())}/games/archives"
    )
    try:
        archive_data = json.loads(
            _http_get(archive_url, "application/json").decode("utf-8")
        )
    except Exception as exc:
        raise RuntimeError(f"No se pudo consultar Chess.com para '{username}': {exc}") from exc

    allowed = set(_months_from(since, until))
    selected = []
    for url in archive_data.get("archives", []):
        match = re.search(r"/(\d{4})/(\d{1,2})$", url)
        if match and (int(match.group(1)), int(match.group(2))) in allowed:
            selected.append(url)

    if not selected:
        raise RuntimeError(
            f"Chess.com no encontro archivos para '{username}' en el rango solicitado"
        )

    blocks = []
    for url in selected:
        try:
            pgn = _http_get(url + "/pgn", "application/x-chess-pgn")
            if pgn.strip():
                blocks.append(pgn.rstrip())
        except Exception as exc:
            raise RuntimeError(f"Error descargando Chess.com {url}: {exc}") from exc
    output.write_bytes(b"\n\n".join(blocks) + b"\n")
    return output


def download_history(
    site: str,
    username: str,
    destination: str | Path,
    since: datetime,
    until: datetime | None = None,
) -> Path:
    normalized = site.strip().lower().replace("https://", "").replace("http://", "").strip("/")
    if normalized.startswith("lichess"):
        return download_lichess(username, destination, since, until)
    if normalized.startswith("chess.com"):
        return download_chesscom(username, destination, since, until or datetime.now())
    raise ValueError("Sitio no soportado. Usa lichess.com o chess.com")
