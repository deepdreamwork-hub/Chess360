"""Descarga automatica de historiales PGN."""

from __future__ import annotations

import json
import re
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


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
    retryable_http_codes = {429, 500, 502, 503, 504}
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                return response.read()
        except urllib.error.HTTPError as exc:
            if exc.code not in retryable_http_codes or attempt == 2:
                raise
            time.sleep(0.5 * (attempt + 1))
        except (TimeoutError, socket.timeout):
            if attempt == 2:
                raise
            time.sleep(0.5 * (attempt + 1))
        except (urllib.error.URLError, socket.gaierror) as exc:
            reason = exc.reason if isinstance(exc, urllib.error.URLError) else exc
            is_temporary_dns_error = (
                isinstance(reason, socket.gaierror)
                and reason.errno == socket.EAI_AGAIN
            )
            if is_temporary_dns_error:
                if attempt == 2:
                    raise RuntimeError(
                        "No se pudo resolver el servidor de la API tras 3 intentos; "
                        "comprueba la conexión o el DNS. Este error no confirma que "
                        "el usuario sea inválido."
                    ) from exc
                time.sleep(0.5 * (attempt + 1))
                continue
            if isinstance(reason, (TimeoutError, socket.timeout)):
                if attempt == 2:
                    raise
                time.sleep(0.5 * (attempt + 1))
                continue
            raise
    raise RuntimeError("No se pudo completar la solicitud HTTP.")


def _http_json(url: str) -> dict[str, Any]:
    try:
        payload = json.loads(_http_get(url).decode("utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"No se pudo consultar la API pública: {exc}") from exc
    if not isinstance(payload, dict):
        raise RuntimeError("La API pública devolvió una respuesta JSON inesperada.")
    return payload


def fetch_player_stats(site: str, username: str) -> dict[str, Any]:
    """Obtiene perfil y estadísticas públicas sin descargar partidas."""
    username = username.strip()
    if not username:
        raise ValueError("El nombre de usuario no puede estar vacío.")
    normalized = site.strip().lower().replace("https://", "").replace(
        "http://", ""
    ).strip("/")
    encoded_username = urllib.parse.quote(username.lower(), safe="")

    if normalized.startswith("chess.com"):
        base_url = f"https://api.chess.com/pub/player/{encoded_username}"
        profile = _http_json(base_url)
        stats = _http_json(f"{base_url}/stats")
        modality_names = {
            "chess_bullet": "bala",
            "chess_blitz": "blitz",
            "chess_rapid": "rapida",
            "chess_daily": "correspondencia",
            "chess960_daily": "chess960_correspondencia",
        }
        modalities = {}
        for key, label in modality_names.items():
            data = stats.get(key)
            if not isinstance(data, dict):
                continue
            last = data.get("last") or {}
            best = data.get("best") or {}
            record = data.get("record") or {}
            modalities[label] = {
                "rating": last.get("rating"),
                "peak_rating": best.get("rating"),
                "games": sum(
                    record.get(result, 0) or 0
                    for result in ("win", "loss", "draw")
                ),
                "wins": record.get("win"),
                "losses": record.get("loss"),
                "draws": record.get("draw"),
            }
        country_url = profile.get("country") or ""
        return {
            "plataforma": "chess.com",
            "usuario": profile.get("username", username),
            "nombre": profile.get("name"),
            "url": profile.get("url")
            or f"https://www.chess.com/member/{encoded_username}",
            "pais": country_url.rstrip("/").rsplit("/", 1)[-1] or None,
            "modalidades": modalities,
        }

    if normalized.startswith("lichess"):
        base_url = f"https://lichess.org/api/user/{encoded_username}"
        profile = _http_json(base_url)
        modality_names = {
            "bullet": "bala",
            "blitz": "blitz",
            "rapid": "rapida",
            "classical": "clasica",
            "correspondence": "correspondencia",
            "ultraBullet": "ultrarrapida",
        }
        modalities = {}
        for key, label in modality_names.items():
            data = (profile.get("perfs") or {}).get(key)
            if not isinstance(data, dict):
                continue
            modalities[label] = {
                "rating": data.get("rating"),
                "peak_rating": None,
                "games": data.get("games"),
                "wins": None,
                "losses": None,
                "draws": None,
            }
        count = profile.get("count") or {}
        profile_info = profile.get("profile") or {}
        return {
            "plataforma": "lichess",
            "usuario": profile.get("username", username),
            "nombre": profile_info.get("realName"),
            "url": f"https://lichess.org/@/{encoded_username}",
            "pais": profile_info.get("country"),
            "record_global": {
                "games": count.get("all"),
                "wins": count.get("win"),
                "losses": count.get("loss"),
                "draws": count.get("draw"),
            },
            "modalidades": modalities,
        }

    raise ValueError("Sitio no soportado. Usa lichess.com o chess.com")


def _utc_millis(value: datetime, timezone_name: str) -> str:
    try:
        user_timezone = ZoneInfo(timezone_name)
    except ZoneInfoNotFoundError as exc:
        raise ValueError(f"Zona horaria IANA no válida: {timezone_name}") from exc
    localized = (
        value.replace(tzinfo=user_timezone)
        if value.tzinfo is None
        else value.astimezone(user_timezone)
    )
    return str(int(localized.timestamp() * 1000))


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
    timezone_name: str = "UTC",
) -> Path:
    username = _safe_username(username)
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    output = destination / f"lichess_{username}_{stamp}.pgn"

    params = {
        "perfType": "ultraBullet,bullet,blitz,rapid,classical",
        "clocks": "true",
        "evals": "true",
        "opening": "true",
        "moves": "true",
    }
    if since is not None:
        params["since"] = _utc_millis(since, timezone_name)
    if until is not None:
        params["until"] = _utc_millis(until, timezone_name)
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
    if not content.strip():
        raise RuntimeError(
            f"Lichess no devolvio partidas para '{username}' en el rango solicitado"
        )
    output.write_bytes(content)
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
            stripped_pgn = pgn.lstrip().lower()
            if stripped_pgn.startswith(b"<!doctype html") or stripped_pgn.startswith(
                b"<html"
            ):
                raise RuntimeError(
                    "Chess.com devolvió una respuesta HTML en vez de PGN"
                )
            if pgn.strip():
                blocks.append(pgn.rstrip())
        except Exception as exc:
            if blocks:
                partial_output = destination / (
                    f"chesscom_{username}_{stamp}_parcial.pgn"
                )
                partial_output.write_bytes(b"\n\n".join(blocks) + b"\n")
                raise RuntimeError(
                    f"Se interrumpió la descarga de Chess.com en {url}: {exc}. "
                    f"Se conservaron las partidas obtenidas antes del corte en: "
                    f"{partial_output}"
                ) from exc
            raise RuntimeError(f"Error descargando Chess.com {url}: {exc}") from exc
    if not blocks:
        raise RuntimeError(
            f"Chess.com no devolvió partidas para '{username}' "
            "en los archivos mensuales seleccionados"
        )
    output.write_bytes(b"\n\n".join(blocks) + b"\n")
    return output


def download_history(
    site: str,
    username: str,
    destination: str | Path,
    since: datetime,
    until: datetime | None = None,
    timezone_name: str = "UTC",
) -> Path:
    normalized = site.strip().lower().replace("https://", "").replace("http://", "").strip("/")
    if normalized.startswith("lichess"):
        return download_lichess(
            username, destination, since, until, timezone_name
        )
    if normalized.startswith("chess.com"):
        return download_chesscom(username, destination, since, until or datetime.now())
    raise ValueError("Sitio no soportado. Usa lichess.com o chess.com")
