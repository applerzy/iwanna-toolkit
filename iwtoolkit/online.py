"""Online catalogs and safe game downloads."""

from collections import deque
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, replace
from email.message import Message
from email.utils import collapse_rfc2231_value
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import unquote, urlencode, urljoin, urlsplit
from urllib.request import Request, urlopen
import json
import os
import re
import stat
import struct
import subprocess
import tarfile
import tempfile
import threading
import time
import unicodedata
import zipfile
import zlib

from .detector import HELPERS, WIN_NAMES

POPULAR_TAGS: tuple[str, ...] = (
    "needle", "avoidance", "adventure", "boss", "trap",
    "gimmick", "medley", "short", "puzzle", "art", "story",
)

POPULAR_ENGINES: tuple[str, ...] = (
    "GameMaker 8",
    "GameMaker: Studio",
    "GameMaker: Studio 2",
    "Multimedia Fusion 2",
    "CIW",
)

_DF = "https://api.delicious-fruit.com"
_ARCHIVE = "https://fangame-archive.com"
_CHUNK = 256 * 1024
_PARALLEL_WORKERS = 4
_PARALLEL_MIN_BYTES = 2 * 1024 * 1024
_SUFFIXES = {".zip", ".7z", ".rar", ".exe"}
_WEB_HOSTS = ("mediafire.com", "drive.google.com", "mega.nz", "dropbox.com")
_INVALID_NAME = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f-\x9f\ud800-\udfff]')
_RESERVED_NAME = re.compile(r"CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[1-9¹²³]", re.I)
_NETWORK_ERRORS = (OSError, HTTPException, ValueError)


class OnlineError(RuntimeError):
    """Network, API, or archive error from online library operations."""


class DownloadCancelled(Exception):
    """Raised when a download or extraction is cancelled via cancel_event."""


@dataclass(frozen=True)
class GameReview:
    review_id: int
    author: str
    rating: float | None = None      # 0.0 ~ 10.0
    difficulty: float | None = None  # 0.0 ~ 100.0
    comment: str = ""
    date_created: str = ""           # YYYY-MM-DD


@dataclass(frozen=True)
class CatalogGame:
    source: str
    game_id: int
    title: str
    creators: tuple[str, ...] = ()
    rating: float | None = None
    difficulty: float | None = None
    rating_count: int = 0
    release_date: str = ""
    engine: str = ""
    tags: tuple[str, ...] = ()
    download_url: str = ""
    page_url: str = ""
    file_size: int = 0
    screenshot_urls: tuple[str, ...] = ()
    description: str = ""
    is_direct_download: bool = False
    reviews: tuple[GameReview, ...] = ()


@dataclass(frozen=True)
class DownloadResult:
    archive_path: Path | None
    extract_dir: Path
    primary_game_path: Path | None
    extracted: bool
    note: str = ""


def _http_url(url):
    try:
        parts = urlsplit(url)
        if parts.scheme in ("http", "https") and parts.hostname:
            return parts
    except ValueError:
        pass
    return None


def is_direct_download_url(url: str) -> bool:
    parts = _http_url(url)
    if parts is None:
        return False
    host = parts.hostname.rstrip(".")
    if host == "file.fangame-archive.com":
        return True
    if Path(unquote(parts.path)).suffix.lower() not in _SUFFIXES:
        return False
    if any(host == domain or host.endswith("." + domain) for domain in _WEB_HOSTS):
        if host in ("dropbox.com", "www.dropbox.com"):
            return "dl=1" in parts.query.split("&")
        return (host.endswith(".mediafire.com") and host != "www.mediafire.com"
                and parts.path.startswith("/download/"))
    return True


def _reserved(name):
    return _RESERVED_NAME.fullmatch(name.partition(".")[0].rstrip(" "))


def sanitize_folder_name(title: str, game_id: int | None = None) -> str:
    name = _INVALID_NAME.sub("", title).strip(" .")
    name = name.encode("utf-16-le")[:160].decode("utf-16-le", errors="ignore").rstrip(" .")
    if _reserved(name):
        name = "_" + name.encode("utf-16-le")[:158].decode("utf-16-le", errors="ignore").rstrip(" .")
    return name or f"game_{game_id or 0}"


def _open_http(url, timeout, *, accept=None, extra_headers=None, method=None):
    if _http_url(url) is None:
        raise OnlineError("Expected an HTTP or HTTPS URL.")
    headers = {"User-Agent": "i-wanna-toolkit"}
    if accept:
        headers["Accept"] = accept
    if extra_headers:
        headers.update(extra_headers)
    try:
        req = Request(url, headers=headers, method=method) if method else Request(url, headers=headers)
        return urlopen(req, timeout=timeout)
    except HTTPError as exc:
        exc.close()
        raise


def _get_json(url, timeout, *, accept="application/json"):
    with _open_http(url, timeout, accept=accept) as response:
        return json.load(response)


def _catalog_json(url, timeout):
    try:
        return _get_json(url, timeout)
    except _NETWORK_ERRORS as exc:
        raise OnlineError(f"Catalog request failed: {exc}") from exc


def _rows(payload):
    if isinstance(payload, dict):
        for key in ("games", "results", "data", "items"):
            if key in payload:
                return _rows(payload[key])
    elif isinstance(payload, list) and all(isinstance(item, dict) for item in payload):
        return payload
    raise OnlineError("Unexpected catalog response: expected a list of games.")


def _score(value, maximum, digits, divisor=1):
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return round(number / divisor, digits) if 0 <= number <= maximum else None


def _split_names(value, *, archive=False):
    if isinstance(value, str):
        value = re.split(r"[,;/、]|\s+&\s+", value) if archive else [value]
    if not isinstance(value, (list, tuple)):
        return ()
    return tuple(name.strip() for name in value if isinstance(name, str) and name.strip()
                 and (not archive or name.strip().casefold() != "unknown"))


def _tags(value):
    if isinstance(value, str):
        value = [value]
    return tuple(str(name) for tag in (value or [])
                 if (name := tag.get("name") if isinstance(tag, dict) else tag))


def _df_game(item):
    url = (item.get("url") or "").strip()
    game_id = int(item["id"])
    return CatalogGame(
        "df", game_id, item.get("name") or "",
        creators=_split_names(item.get("author")),
        rating=_score(item.get("rating"), 100, 2, 10),
        difficulty=_score(item.get("difficulty"), 100, 1),
        rating_count=int(item.get("rating_count") or 0),
        release_date=(item.get("date_created") or item.get("dateCreated") or "")[:10],
        tags=_tags(item.get("tags")),
        download_url=url,
        page_url=f"https://delicious-fruit.com/ratings/game_details.php?id={game_id}",
        is_direct_download=is_direct_download_url(url),
    )


def _archive_game(item):
    url = (item.get("url") or "").strip()
    game_id = int(item["id"])
    return CatalogGame(
        "archive", game_id, item.get("title") or "",
        creators=_split_names(item.get("creator"), archive=True),
        rating=_score(item.get("rating"), 10, 2),
        difficulty=_score(item.get("difficulty"), 100, 1),
        rating_count=int(item.get("rating_count") or 0),
        release_date=(item.get("release_date") or "")[:10],
        engine=(item.get("engine") or "").strip(),
        tags=tuple(str(tag) for tag in (item.get("tags") or []) if tag),
        download_url=url,
        page_url=(item.get("page_url") or f"{_ARCHIVE}/?game={game_id}").strip(),
        file_size=int(item.get("file_size") or 0),
        is_direct_download=is_direct_download_url(url),
    )


def _normalize_rows(rows, normalize):
    try:
        return [normalize(item) for item in rows]
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError) as exc:
        raise OnlineError(f"Invalid catalog game: {exc}") from exc


def _df_reviews(entries) -> tuple[GameReview, ...]:
    out: list[GameReview] = []
    for entry in entries or []:
        if not isinstance(entry, dict) or _flag(entry.get("removed")):
            continue
        comment = (entry.get("comment") or "").strip()
        rating = _score(entry.get("rating"), 100, 1, 10)
        difficulty = _score(entry.get("difficulty"), 100, 1)
        if not comment and rating is None and difficulty is None:
            continue
        author = (entry.get("user_name") or entry.get("username") or "").strip() or "Anonymous"
        try:
            rid = int(entry.get("id") or 0)
        except (TypeError, ValueError):
            rid = 0
        out.append(GameReview(
            review_id=rid,
            author=author,
            rating=rating,
            difficulty=difficulty,
            comment=comment,
            date_created=(entry.get("date_created") or entry.get("dateCreated") or "")[:10],
        ))
    return tuple(out)


def search_df(*, query: str = "", author: str = "", tag: str = "", sort: str = "rating",
              order_dir: str = "", rating_min: float | None = None, rating_max: float | None = None,
              difficulty_min: float | None = None, difficulty_max: float | None = None,
              year_from: int | None = None, year_to: int | None = None,
              has_download: bool = False,
              page: int = 0, limit: int = 30, timeout: float = 15.0) -> tuple[list[CatalogGame], bool]:
    order = {"rating": "rating", "difficulty": "difficulty", "date": "date_created", "name": "name"}
    limit = max(1, int(limit))
    fetch_limit = min(limit * 2, 60) if has_download else limit
    direction = order_dir.upper() if order_dir and order_dir.upper() in ("ASC", "DESC") else (
        "ASC" if sort == "name" else "DESC"
    )
    # A constant page size preserves the API's page-based offset.
    params = dict(limit=fetch_limit, page=max(0, int(page)), orderCol=order.get(sort, "rating"),
                  orderDir=direction)
    params.update((key, value.strip()) for key, value in
                  (("name", query), ("author", author), ("tags", tag)) if value.strip())
    if rating_min is not None:
        params["ratingFrom"] = max(0, min(100, int(round(float(rating_min) * 10))))
    if rating_max is not None:
        params["ratingTo"] = max(0, min(100, int(round(float(rating_max) * 10))))
    if difficulty_min is not None:
        params["difficultyFrom"] = max(0, min(100, int(round(float(difficulty_min)))))
    if difficulty_max is not None:
        params["difficultyTo"] = max(0, min(100, int(round(float(difficulty_max)))))
    if year_from is not None:
        params["createdFrom"] = f"{int(year_from):04d}-01-01"
    if year_to is not None:
        params["createdTo"] = f"{int(year_to):04d}-12-31"
    rows = _rows(_catalog_json(f"{_DF}/games?{urlencode(params)}", timeout))
    games = _normalize_rows(rows, _df_game)
    if has_download:
        games = [g for g in games if g.download_url]
    return games[:limit], len(rows) >= fetch_limit


def _flag(value):
    return value is True or value == 1 or (
        isinstance(value, str) and value.casefold() in ("true", "1", "yes")
    )


def _df_screenshots(entries):
    for entry in entries or []:
        if not isinstance(entry, dict) or not _flag(entry.get("approved")):
            continue
        if _flag(entry.get("deleted")) or _flag(entry.get("is_deleted")) or entry.get("deleted_at"):
            continue
        value = entry.get("url") or entry.get("path") or entry.get("filename")
        if isinstance(value, str) and value.strip():
            url = urljoin("https://delicious-fruit.com/screenshots/", value.strip())
            if _http_url(url) is not None:
                yield url


def fetch_df_detail(game_id: int, *, timeout: float = 15.0) -> CatalogGame:
    game_id = int(game_id)
    payload = _catalog_json(f"{_DF}/composite/games/{game_id}/all", timeout)
    if not isinstance(payload, dict):
        raise OnlineError("Unexpected Delicious Fruit detail response.")
    game = payload.get("game", payload)
    if not isinstance(game, dict):
        raise OnlineError("Unexpected Delicious Fruit game data.")
    item = {"id": game_id, **game}
    summary = payload.get("ratings", item.get("ratings"))
    for key in ("rating", "difficulty", "rating_count"):
        if key in payload and payload[key] is not None:
            item[key] = payload[key]
        elif item.get(key) is None and isinstance(summary, dict) and key in summary:
            item[key] = summary[key]
    if isinstance(summary, list):
        counts = {}
        for key in ("rating", "difficulty"):
            if item.get(key) is None or key == "rating":
                values = [score for row in summary if isinstance(row, dict)
                          and (score := _score(row.get(key), 100, 8)) is not None]
                counts[key] = len(values)
                if values and item.get(key) is None:
                    item[key] = sum(values) / len(values)
        if item.get("rating_count") is None:
            item["rating_count"] = counts.get("rating", 0)
    item["tags"] = payload.get("tags", game.get("tags"))
    result = _normalize_rows([item], _df_game)[0]
    return replace(
        result,
        description=payload.get("owner_bio") or game.get("owner_bio") or "",
        screenshot_urls=tuple(dict.fromkeys(_df_screenshots(payload.get("screenshots", game.get("screenshots"))))),
        reviews=_df_reviews(payload.get("reviews", game.get("reviews"))),
    )


def fetch_df_reviews(game_id: int, *, limit: int = 30, page: int = 0,
                     timeout: float = 15.0) -> list[GameReview]:
    params = dict(limit=max(1, int(limit)), page=max(0, int(page)))
    payload = _catalog_json(f"{_DF}/games/{int(game_id)}/reviews?{urlencode(params)}", timeout)
    rows = payload if isinstance(payload, list) else (
        payload.get("reviews", []) if isinstance(payload, dict) else []
    )
    return list(_df_reviews(rows))


def find_df_reviews_by_title(title: str, *, limit: int = 25,
                             timeout: float = 12.0) -> tuple[int | None, list[GameReview]]:
    wanted = _normalized_title(title)
    if not wanted:
        return None, []
    games, _ = search_df(query=title, limit=8, timeout=timeout)
    match = next((g for g in games if _normalized_title(g.title) == wanted), None)
    if match is None:
        return None, []
    try:
        revs = fetch_df_reviews(match.game_id, limit=limit, timeout=timeout)
        if revs:
            return match.game_id, revs
    except OnlineError:
        pass
    try:
        det = fetch_df_detail(match.game_id, timeout=timeout)
        return match.game_id, list(det.reviews)
    except OnlineError:
        return match.game_id, []


def search_archive(*, query: str = "", creator: str = "", tag: str = "", tag_not: str = "",
                   engine: str = "", sort: str = "rating", order_dir: str = "desc",
                   rating_min: float | None = None, rating_max: float | None = None,
                   difficulty_min: float | None = None, difficulty_max: float | None = None,
                   year_from: int | None = None, year_to: int | None = None,
                   offset: int = 0, limit: int = 30, direct_only: bool = False,
                   timeout: float = 15.0) -> tuple[list[CatalogGame], int]:
    limit = max(1, int(limit))
    offset = max(0, int(offset))
    params = dict(limit=min(limit * 3, 100) if direct_only else limit, offset=offset,
                  sort=sort if sort in ("rating", "difficulty", "date", "title") else "rating")
    if order_dir and order_dir.lower() in ("asc", "desc") and order_dir.lower() != "desc":
        params["order"] = order_dir.lower()
    params.update((key, value.strip()) for key, value in
                  (("q", query), ("creator", creator), ("tag", tag), ("tag_not", tag_not), ("engine", engine))
                  if value.strip())
    if rating_min is not None:
        params["rating_min"] = max(0.0, min(10.0, float(rating_min)))
    if rating_max is not None:
        params["rating_max"] = max(0.0, min(10.0, float(rating_max)))
    if difficulty_min is not None:
        params["difficulty_min"] = max(0.0, min(100.0, float(difficulty_min)))
    if difficulty_max is not None:
        params["difficulty_max"] = max(0.0, min(100.0, float(difficulty_max)))
    if year_from is not None or year_to is not None:
        lo = f"{int(year_from):04d}-01-01" if year_from is not None else ""
        hi = f"{int(year_to):04d}-12-31" if year_to is not None else ""
        params["date_in"] = f"{lo}:{hi}"
    payload = _catalog_json(f"{_ARCHIVE}/api/all?{urlencode(params)}", timeout)
    rows = _rows(payload)
    games = _normalize_rows(rows, _archive_game)
    total = payload.get("total", payload.get("catalog_size")) if isinstance(payload, dict) else None
    try:
        total = int(total)
    except (TypeError, ValueError, OverflowError):
        total = offset + len(rows)
    if direct_only:
        games = [game for game in games if game.is_direct_download]
    return games[:limit], total


def random_archive(*, count: int = 20, timeout: float = 15.0) -> list[CatalogGame]:
    payload = _catalog_json(f"{_ARCHIVE}/api/random?count={int(count)}", timeout)
    return _normalize_rows(_rows(payload), _archive_game)


def _normalized_title(title):
    text = unicodedata.normalize("NFKC", title).casefold()
    return " ".join("".join(ch for ch in text if ch.isalnum() or ch.isspace()).split())


def find_archive_mirror(title: str, *, timeout: float = 12.0) -> CatalogGame | None:
    wanted = _normalized_title(title)
    if not wanted:
        return None
    games, _ = search_archive(query=title, limit=25, timeout=timeout)
    best, best_score = None, 0.0
    for game in games:
        if not game.is_direct_download:
            continue
        candidate = _normalized_title(game.title)
        if candidate == wanted:
            return game
        short, long = sorted((wanted, candidate), key=len)
        if len(short) >= 8 and f" {short} " in f" {long} ":
            score = len(short) / len(long)
            if score >= 0.8 and score > best_score:
                best, best_score = game, score
    return best


def _content_length(response):
    try:
        size = int(response.headers.get("Content-Length", ""))
        return size if size >= 0 else None
    except (TypeError, ValueError):
        return None


def fetch_image_bytes(url: str, *, timeout: float = 10.0, max_bytes: int = 8 * 1024 * 1024) -> bytes:
    try:
        with _open_http(url, timeout) as response:
            total = _content_length(response)
            if max_bytes < 0 or (total is not None and total > max_bytes):
                raise OnlineError("Image exceeds the size limit.")
            data = response.read(max_bytes + 1)
            if len(data) > max_bytes:
                raise OnlineError("Image exceeds the size limit.")
            if not data or (total is not None and len(data) != total):
                raise OnlineError("Image response is empty or incomplete.")
            return data
    except _NETWORK_ERRORS as exc:
        raise OnlineError(f"Image download failed: {exc}") from exc


def _check_cancel(cancel_event):
    if cancel_event is not None and cancel_event.is_set():
        raise DownloadCancelled("Download cancelled.")


class _SpeedMeter:
    """Rolling 2.5-second window throughput meter for smooth MB/s & ETA display."""

    def __init__(self):
        self._samples: deque[tuple[float, int]] = deque()
        self._started = time.monotonic()

    def sample(self, total_received: int) -> float:
        now = time.monotonic()
        self._samples.append((now, total_received))
        cutoff = now - 2.5
        while len(self._samples) > 2 and self._samples[0][0] < cutoff:
            self._samples.popleft()
        if len(self._samples) >= 2:
            dt = self._samples[-1][0] - self._samples[0][0]
            if dt >= 0.05:
                return max(0.0, (self._samples[-1][1] - self._samples[0][1]) / dt)
        return total_received / max(now - self._started, 1e-6)


def _parallel_finish_from_first(url, part, first_resp, total, progress_cb, cancel_event, timeout):
    """Stream slice 0 from the already-open GET response while fetching remaining slices in parallel."""
    workers = min(_PARALLEL_WORKERS, max(2, total // (1024 * 1024)))
    span = (total + workers - 1) // workers
    ranges = []
    pos = 0
    while pos < total:
        end = min(total - 1, pos + span - 1)
        ranges.append((pos, end))
        pos = end + 1

    with part.open("wb") as f:
        f.truncate(total)

    lock = threading.Lock()
    meter = _SpeedMeter()
    received = 0
    last_emit = 0.0
    abort = threading.Event()

    def report_chunk(n: int):
        nonlocal received, last_emit
        with lock:
            received += n
            now = time.monotonic()
            if progress_cb is not None and (now - last_emit >= 0.08 or received >= total):
                last_emit = now
                progress_cb(received, total, meter.sample(received))

    def stream_first_slice(start: int, end: int):
        expected = end - start + 1
        got = 0
        read = getattr(first_resp, "read1", first_resp.read)
        with part.open("r+b") as out:
            out.seek(start)
            while got < expected:
                if abort.is_set():
                    return
                _check_cancel(cancel_event)
                chunk = read(min(_CHUNK, expected - got))
                if not chunk:
                    break
                out.write(chunk)
                got += len(chunk)
                report_chunk(len(chunk))
        if got != expected:
            abort.set()
            raise OnlineError(f"Primary slice incomplete ({got}/{expected})")

    def fetch_range_slice(start: int, end: int):
        expected = end - start + 1
        got = 0
        for attempt in range(3):
            if abort.is_set():
                return
            _check_cancel(cancel_event)
            req_start = start + got
            try:
                with _open_http(
                    url, timeout,
                    extra_headers={"Accept-Encoding": "identity", "Range": f"bytes={req_start}-{end}"},
                ) as resp:
                    status = getattr(resp, "status", None)
                    if status != 206:
                        raise OnlineError(f"Expected 206 Partial Content, got {status}")
                    read = getattr(resp, "read1", resp.read)
                    with part.open("r+b") as out:
                        out.seek(req_start)
                        while got < expected:
                            if abort.is_set():
                                return
                            _check_cancel(cancel_event)
                            chunk = read(min(_CHUNK, expected - got))
                            if not chunk:
                                break
                            out.write(chunk)
                            got += len(chunk)
                            report_chunk(len(chunk))
                if got == expected:
                    return
                raise OnlineError(f"Range slice incomplete ({got}/{expected})")
            except DownloadCancelled:
                abort.set()
                raise
            except _NETWORK_ERRORS as exc:
                if attempt == 2 or abort.is_set():
                    abort.set()
                    raise OnlineError(f"Parallel slice failed: {exc}") from exc
                time.sleep(0.4 * (attempt + 1))

    try:
        with ThreadPoolExecutor(max_workers=len(ranges)) as pool:
            futs = [pool.submit(stream_first_slice, ranges[0][0], ranges[0][1])]
            for s, e in ranges[1:]:
                futs.append(pool.submit(fetch_range_slice, s, e))
            for fut in as_completed(futs):
                fut.result()
    except Exception:
        abort.set()
        part.unlink(missing_ok=True)
        raise

    _check_cancel(cancel_event)
    if received != total or part.stat().st_size != total:
        part.unlink(missing_ok=True)
        raise OnlineError("Parallel download size mismatch.")
    if progress_cb is not None:
        progress_cb(total, total, meter.sample(total))
    return first_resp.headers


def _stream_download(url, part, progress_cb, cancel_event, timeout):
    _check_cancel(cancel_event)
    meter = _SpeedMeter()
    last_emit = 0.0
    try:
        with _open_http(url, timeout, extra_headers={"Accept-Encoding": "identity"}) as response:
            total = _content_length(response)
            accept_ranges = (response.headers.get("Accept-Ranges") or "").lower()
            is_html = "text/html" in (response.headers.get("Content-Type") or "").lower()
            if (total is not None and total >= _PARALLEL_MIN_BYTES
                    and "bytes" in accept_ranges and not is_html):
                try:
                    return _parallel_finish_from_first(url, part, response, total, progress_cb, cancel_event, timeout)
                except DownloadCancelled:
                    raise
                except OnlineError:
                    part.unlink(missing_ok=True)
                    # Fall back to clean single-stream retry below.
                    return _stream_download_single(url, part, progress_cb, cancel_event, timeout)

            with part.open("xb") as target:
                received = 0
                read = getattr(response, "read1", response.read)
                while True:
                    _check_cancel(cancel_event)
                    data = read(_CHUNK)
                    if not data:
                        break
                    target.write(data)
                    received += len(data)
                    if progress_cb is not None:
                        progress_cb(received, total, meter.sample(received))
                _check_cancel(cancel_event)
                if not received or (total is not None and received != total):
                    raise OnlineError("Download is empty or incomplete.")
                return response.headers
    except _NETWORK_ERRORS as exc:
        _check_cancel(cancel_event)
        raise OnlineError(f"Download failed: {exc}") from exc


def _stream_download_single(url, part, progress_cb, cancel_event, timeout):
    meter = _SpeedMeter()
    try:
        with _open_http(url, timeout, extra_headers={"Accept-Encoding": "identity"}) as response, part.open("xb") as target:
            total = _content_length(response)
            received = 0
            read = getattr(response, "read1", response.read)
            while True:
                _check_cancel(cancel_event)
                data = read(_CHUNK)
                if not data:
                    break
                target.write(data)
                received += len(data)
                if progress_cb is not None:
                    progress_cb(received, total, meter.sample(received))
            _check_cancel(cancel_event)
            if not received or (total is not None and received != total):
                raise OnlineError("Download is empty or incomplete.")
            return response.headers
    except _NETWORK_ERRORS as exc:
        _check_cancel(cancel_event)
        raise OnlineError(f"Download failed: {exc}") from exc


def _safe_component(name):
    return bool(name and name.rstrip(" .") == name and not _INVALID_NAME.search(name)
                and not _reserved(name) and len(name.encode("utf-16-le")) <= 510)


def _disposition_filename(headers):
    value = headers.get("Content-Disposition")
    if not value:
        return ""
    message = Message()
    message["Content-Disposition"] = value
    options = message.get_params(header="Content-Disposition", unquote=False) or ()
    for key, parameter in options:
        if key == "filename" and isinstance(parameter, tuple):
            return collapse_rfc2231_value(parameter, errors="replace").strip('"')
    return message.get_filename() or ""


def _archive_parts(name):
    parts = name.replace("\\", "/").removesuffix("/").split("/")
    if not all(_safe_component(part) for part in parts):
        raise OnlineError(f"Unsafe archive path: {name!r}")
    return parts


def _legacy_zip_name(info):
    if info.flag_bits & 0x800:
        return info.orig_filename
    raw = info.orig_filename.encode("cp437")
    extra = info.extra
    while len(extra) >= 4:
        tag, size = struct.unpack_from("<HH", extra)
        field, extra = extra[4:4 + size], extra[4 + size:]
        if tag == 0x7075 and len(field) == size and size >= 5 and field[0] == 1:
            if int.from_bytes(field[1:5], "little") == zlib.crc32(raw):
                return field[5:].decode("utf-8")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        pass

    candidates = []
    for encoding in ("gbk", "shift_jis", "cp932"):
        try:
            name = raw.decode(encoding)
        except UnicodeDecodeError:
            continue
        # Favor full-width kana over half-width mojibake when both codecs accept the bytes.
        score = sum(3 if "\u3041" <= ch <= "\u30ff" else
                    -4 if "\uff61" <= ch <= "\uff9f" or "\ue000" <= ch <= "\uf8ff" else 0
                    for ch in name)
        candidates.append((score, name))
    return max(candidates, key=lambda pair: pair[0])[1] if candidates else info.orig_filename


def _write_members(folder, members, open_member, cancel_event):
    paths = {}
    for member, name, is_dir in members:
        _check_cancel(cancel_event)
        parts = _archive_parts(name)
        for depth in range(1, len(parts) + 1):
            relative = tuple(parts[:depth])
            key = tuple(part.casefold() for part in relative)
            directory = depth < len(parts) or is_dir
            previous = paths.setdefault(key, (relative, directory))
            if previous != (relative, directory):
                raise OnlineError(f"Conflicting archive path: {name!r}")
        path = folder.joinpath(*parts)
        if is_dir:
            path.mkdir(parents=True, exist_ok=True)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            with open_member(member) as source, path.open("xb") as target:
                while True:
                    _check_cancel(cancel_event)
                    data = source.read(_CHUNK)
                    if not data:
                        break
                    target.write(data)


def _zip_members(bundle):
    for info in bundle.infolist():
        name = _legacy_zip_name(info)
        kind = stat.S_IFMT(info.external_attr >> 16)
        if kind not in (0, stat.S_IFREG, stat.S_IFDIR) or info.external_attr & 0x400:
            raise OnlineError(f"Unsupported archive member: {name!r}")
        yield info, name, name.endswith(("/", "\\")) or kind == stat.S_IFDIR


def _tar_members(bundle):
    for member in bundle:
        if not (member.isfile() or member.isdir()):
            raise OnlineError(f"Unsupported archive member: {member.name!r}")
        yield member, member.name, member.isdir()


def _extract_external(part, folder, cancel_event, timeout):
    if os.name != "nt":
        return False
    # Use the system bsdtar as a reader. Python alone writes member paths to disk.
    tool = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "tar.exe"
    if not tool.is_file():
        return False
    tar_path = part.with_suffix(".tar")
    with tar_path.open("xb") as output, subprocess.Popen(
        [str(tool), "-cPf", "-", "--format", "pax", "@" + str(part.resolve())],
        stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW,
    ) as process:
        deadline = time.monotonic() + timeout
        try:
            while process.poll() is None:
                _check_cancel(cancel_event)
                if time.monotonic() >= deadline:
                    raise OnlineError("Archive conversion timed out.")
                try:
                    process.wait(timeout=0.1)
                except subprocess.TimeoutExpired:
                    continue
        finally:
            if process.poll() is None:
                process.kill()
        if process.returncode != 0:
            raise OnlineError("Windows tar could not read the archive.")
    with tarfile.open(tar_path, mode="r:") as bundle:
        _write_members(folder, _tar_members(bundle), bundle.extractfile, cancel_event)
    return True


def _is_link(path):
    return path.is_symlink() or bool(getattr(path.lstat(), "st_file_attributes", 0) & 0x400)


def detect_primary_game_file(folder: Path) -> Path | None:
    if not folder.is_dir() or _is_link(folder):
        return None
    paired, loose, unpaired = [], [], []
    pending = [(folder, 0)]
    while pending:
        directory, depth = pending.pop()
        data_files, executables = [], []
        for path in directory.iterdir():
            if _is_link(path):
                continue
            if depth < 3 and path.is_dir():
                pending.append((path, depth + 1))
            elif path.is_file():
                name = path.name.casefold()
                if name in WIN_NAMES:
                    data_files.append(path)
                elif (path.suffix.casefold() == ".exe" and name not in HELPERS
                      and not re.search(r"(?:^|[ _.-])(?:unins|setup|install|vcredist|dxsetup)|_iwmod", name)):
                    executables.append(path)
        if data_files:
            loose.extend(data_files)
            paired.extend(executables)
        else:
            unpaired.extend(executables)
    if loose and not paired:
        return min(loose, key=lambda path: (WIN_NAMES.index(path.name.casefold()), str(path).casefold()))
    if paired or unpaired:
        return max(paired or unpaired, key=lambda path: (path.stat().st_size, str(path).casefold()))
    return None


def find_local_downloaded_game(dest_root: Path, title: str, game_id: int | None = None) -> Path | None:
    """Return the primary game executable if this title is already downloaded in dest_root."""
    folder = Path(dest_root) / sanitize_folder_name(title, game_id)
    if not folder.is_dir():
        return None
    return detect_primary_game_file(folder)


def _download_format(part, names, headers):
    with part.open("rb") as source:
        prefix = source.read(256)
    for signature, suffix in ((b"PK\x03\x04", ".zip"), (b"PK\x05\x06", ".zip"),
                              (b"MZ", ".exe"), (b"7z\xbc\xaf\x27", ".7z"), (b"Rar!", ".rar")):
        if prefix.startswith(signature):
            return suffix
    if "text/html" in headers.get("Content-Type", "").lower() or prefix.lstrip().startswith(b"<"):
        raise OnlineError("The download returned a web page instead of a game file.")
    for name in names:
        suffix = Path(name).suffix.lower()
        if suffix in _SUFFIXES:
            return suffix
    raise OnlineError("Unrecognized game download format.")


def _publish_game(folder, dest_root, folder_name):
    # Windows rename refuses every existing destination. On POSIX a directory
    # rename can replace an empty directory, so skip existing paths explicitly.
    number = 1
    while True:
        target = dest_root / (folder_name if number == 1 else f"{folder_name} ({number})")
        if not os.path.lexists(target):
            try:
                return folder.rename(target)
            except OSError:
                if not os.path.lexists(target):
                    raise
        number += 1


def download_and_extract(url: str, dest_root: Path, folder_name: str, *, progress_cb=None,
                         cancel_event=None, timeout: float = 30.0) -> DownloadResult:
    _check_cancel(cancel_event)
    folder_name = sanitize_folder_name(folder_name)
    parts = _http_url(url)
    if parts is None:
        raise OnlineError("Expected an HTTP or HTTPS URL.")
    archive_name, note, extracted = None, "", False

    def report(received, total, speed):
        if progress_cb is not None:
            progress_cb(received, total, speed, "downloading")

    try:
        dest_root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".iwdownload-", dir=dest_root) as temporary:
            temp = Path(temporary)
            part = temp / "game.part"
            folder = temp / "game"
            headers = _stream_download(url, part, report, cancel_event, timeout)
            names = (_disposition_filename(headers), unquote(parts.path.rsplit("/", 1)[-1]))
            suffix = _download_format(part, names, headers)
            folder.mkdir()
            if suffix != ".exe" and progress_cb is not None:
                progress_cb(0, None, 0.0, "extracting")
            _check_cancel(cancel_event)
            if suffix == ".zip":
                with zipfile.ZipFile(part) as bundle:
                    _write_members(folder, _zip_members(bundle), bundle.open, cancel_event)
                extracted = True
            elif suffix in (".7z", ".rar"):
                extracted = _extract_external(part, folder, cancel_event, timeout)
            if extracted:
                children = list(folder.iterdir())
                if (len(children) == 1 and children[0].is_dir()
                        and children[0].name.casefold() == folder_name.casefold()):
                    folder = children[0]
            else:
                filename = next((name for name in names if _safe_component(name)
                                 and Path(name).suffix.lower() == suffix), folder_name + suffix)
                part.rename(folder / filename)
                if suffix != ".exe":
                    archive_name = filename
                    note = f"No safe extractor available for {suffix}; extract the archive manually."
            primary = detect_primary_game_file(folder)
            relative = primary.relative_to(folder) if primary is not None else None
            _check_cancel(cancel_event)
            final = _publish_game(folder, dest_root, folder_name)
            return DownloadResult(final / archive_name if archive_name else None, final,
                                  final / relative if relative else None, extracted, note)
    except (OSError, ValueError, RuntimeError, NotImplementedError, zipfile.BadZipFile,
            tarfile.TarError, zlib.error) as exc:
        if isinstance(exc, OnlineError):
            raise
        raise OnlineError(f"Game download or extraction failed: {exc}") from exc
