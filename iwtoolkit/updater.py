"""GitHub Release checks and staged Windows self-updates."""

from dataclasses import dataclass
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import unquote, urlsplit
import os
import re
import tempfile

from .online import (
    DownloadCancelled, OnlineError, _check_cancel, _disposition_filename,
    _get_json, _http_url, _safe_component, _stream_download,
)

GITHUB_REPO = "applerzy/iwanna-toolkit"

_REPO = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9_.-]+")
_VERSION = re.compile(r"(?<![\w.])v?([0-9]+)(?:\.([0-9]+))?(?:\.([0-9]+))?(?![0-9.])", re.I)
_PRERELEASE = re.compile(r"alpha|beta|rc|dev|pre", re.I)


@dataclass(frozen=True)
class UpdateCheckResult:
    status: str
    current_version: str
    latest_version: str = ""
    release_name: str = ""
    release_notes: str = ""
    html_url: str = ""
    asset_name: str = ""
    asset_url: str = ""
    asset_size: int = 0
    repo: str = ""
    error: str = ""


def normalize_repo(repo: str | None) -> str:
    value = (repo or "").strip()
    if "://" in value:
        try:
            parts = urlsplit(value)
        except ValueError:
            return ""
        if (parts.scheme not in ("http", "https") or parts.netloc.lower() not in ("github.com", "www.github.com")
                or parts.query or parts.fragment):
            return ""
        value = parts.path.removeprefix("/")
    value = value.rstrip("/")
    if value.lower().endswith(".git"):
        value = value[:-4]
    if _REPO.fullmatch(value) and value.split("/", 1)[1] not in (".", ".."):
        return value
    return ""


def resolve_repo(override: str | None = None) -> str:
    return (normalize_repo(override) or normalize_repo(os.environ.get("IWTOOLKIT_GITHUB_REPO"))
            or normalize_repo(GITHUB_REPO))


def _version_parts(text):
    match = _VERSION.search(text or "")
    if match is None:
        return None
    try:
        major, minor, patch = (int(component or 0) for component in match.groups())
    except ValueError:
        return None
    return (int(_PRERELEASE.search(text) is None), major, minor, patch)


def parse_version(text: str) -> tuple[int, int, int, int]:
    return _version_parts(text) or (0, 0, 0, 0)


def is_newer_version(latest: str, current: str) -> bool:
    new, old = _version_parts(latest), _version_parts(current)
    return new is not None and old is not None and new > old


def _release_asset(assets):
    best, best_rank = {}, (0, 0)
    for asset in assets:
        name = (asset.get("name") or "").lower()
        if _http_url(asset.get("browser_download_url") or "") is None:
            continue
        if re.search(r"(?:^|[._ -])(?:linux|ubuntu|debian|macos|darwin|osx|android|appimage)(?:[._ -]|$)", name):
            continue
        extension = Path(name).suffix
        if extension in (".exe", ".zip"):
            windows = bool(re.search(r"(?:^|[._ -])(?:windows|win(?:32|64)?)(?:[._ -]|$)", name))
            rank = (2 if extension == ".exe" else 1, int(windows))
            if rank > best_rank:
                best, best_rank = asset, rank
    return best


def check_for_updates(current_version: str, *, repo: str | None = None,
                      timeout: float = 10.0) -> UpdateCheckResult:
    repo = resolve_repo(repo)
    if not repo:
        return UpdateCheckResult("not_configured", current_version)
    try:
        release = _get_json(f"https://api.github.com/repos/{repo}/releases/latest", timeout,
                            accept="application/vnd.github+json")
        latest = release.get("tag_name") or ""
        if not latest.strip():
            raise ValueError("Release is missing its version tag.")
        asset = _release_asset(release.get("assets") or [])
        return UpdateCheckResult(
            "update_available" if is_newer_version(latest, current_version) else "up_to_date",
            current_version, latest_version=latest, release_name=release.get("name") or "",
            release_notes=release.get("body") or "", html_url=release.get("html_url") or "",
            asset_name=asset.get("name") or "", asset_url=asset.get("browser_download_url") or "",
            asset_size=int(asset.get("size") or 0), repo=repo,
        )
    except HTTPError as exc:
        error = "No GitHub Release was found (HTTP 404)." if exc.code == 404 else f"GitHub request failed: {exc}"
    except (OSError, HTTPException, ValueError, AttributeError, TypeError, OverflowError, OnlineError) as exc:
        error = f"GitHub update check failed: {exc}"
    return UpdateCheckResult("error", current_version, repo=repo, error=error)


def download_update_asset(asset_url: str, dest_dir: Path, *, filename: str = "",
                          progress_cb=None, cancel_event=None, timeout: float = 30.0) -> Path:
    _check_cancel(cancel_event)
    parts = _http_url(asset_url)
    if parts is None:
        raise OnlineError("Expected an HTTP or HTTPS asset URL.")
    if filename and not _safe_component(filename):
        raise OnlineError(f"Unsafe update filename: {filename!r}")

    dest_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".iwupdate-", dir=dest_dir) as temporary:
        part = Path(temporary) / "asset.part"
        headers = _stream_download(asset_url, part, progress_cb, cancel_event, timeout)
        if not filename:
            names = (_disposition_filename(headers), unquote(parts.path.rsplit("/", 1)[-1]))
            filename = next((name for name in names if _safe_component(name)), "")
            if not filename:
                raise OnlineError("The update asset has no safe filename.")
        final = dest_dir / filename
        _check_cancel(cancel_event)
        part.replace(final)
        return final


def _cmd_path(path):
    value = str(path)
    if (re.search(r'["\x00-\x1f\x7f]', value)
            or not all(_safe_component(part) for part in path.parts[1:])
            or path.drive.startswith(("\\\\?\\", "\\\\.\\"))):
        raise ValueError(f"Path contains characters unsupported by cmd.exe: {str(path)!r}")
    return value.replace("%", "%%")


def prepare_self_update_script(current_exe: Path, downloaded_exe: Path, script_path: Path,
                               *, pid: int | None = None) -> Path:
    process_id = os.getpid() if pid is None else pid
    if type(process_id) is not int or not 0 < process_id <= 0xffffffff:
        raise ValueError("Invalid process ID.")

    current = current_exe.resolve()
    downloaded = downloaded_exe.resolve()
    backup = current.with_suffix(current.suffix + ".bak")
    staged = current.with_suffix(current.suffix + ".update")
    paths = [path.resolve() for path in (current, downloaded, backup, staged, script_path)]
    if len({os.path.normcase(path) for path in paths}) != len(paths):
        raise ValueError("Update paths must refer to distinct files.")
    current_cmd, downloaded_cmd, backup_cmd, staged_cmd = map(
        _cmd_path, (current, downloaded, backup, staged)
    )
    working_cmd = _cmd_path(current.parent)
    _cmd_path(script_path.resolve())

    script = rf"""@echo off
setlocal EnableExtensions DisableDelayedExpansion
"%SystemRoot%\System32\chcp.com" 65001 >nul || exit /b 1
set "target={current_cmd}"
set "source={downloaded_cmd}"
set "backup={backup_cmd}"
set "staged={staged_cmd}"
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -NonInteractive -Command "$process = Get-Process -Id {process_id} -ErrorAction SilentlyContinue; if ($process) {{ Wait-Process -InputObject $process -ErrorAction Stop }}; exit 0" || goto failed
if not exist "%source%" goto failed
if not exist "%target%" goto failed
if exist "%source%\" goto failed
if exist "%target%\" goto failed
if exist "%staged%" goto failed
if exist "%backup%\" goto failed
copy /b /y "%source%" "%staged%" >nul || goto clean_failed
move /y "%target%" "%backup%" >nul || goto clean_failed
move /y "%staged%" "%target%" >nul || goto restore
start "" /d "{working_cmd}" "%target%" || goto restore
del /f /q "%~f0" & exit /b 0
:restore
copy /b /y "%backup%" "%target%" >nul
:clean_failed
if exist "%staged%" del /f /q "%staged%"
:failed
exit /b 1
"""
    script_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".iwupdate-", dir=script_path.parent) as temporary:
        pending = Path(temporary) / "update.cmd"
        pending.write_text(script, encoding="utf-8", newline="\r\n")
        pending.replace(script_path)
    return script_path
