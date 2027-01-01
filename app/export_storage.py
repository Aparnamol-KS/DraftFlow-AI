"""Storage for local DOCX artifacts and read-only legacy downloads."""

import logging
import os
import re
import stat
import tempfile
import time
from collections import Counter
from pathlib import Path
from threading import Lock
from uuid import uuid4

from app.generation import remaining_time

MANAGED_DIRECTORY = "managed-v2"
EXPORT_ID = re.compile(r"[0-9a-f]{32}")
DOCX_NAME = re.compile(r"[A-Za-z0-9_-]{1,100}\.docx")
_storage_lock = Lock()
_active_downloads: Counter[Path] = Counter()
logger = logging.getLogger(__name__)


def attachment_name(title: str) -> str:
    stem = re.sub(r"[^a-zA-Z0-9_-]+", "_", title).strip("_")[:60]
    if re.fullmatch(r"(?i:CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9])", stem):
        stem = "_" + stem
    return f"{stem or 'business_document'}.docx"


def _plain_stat(path: Path, *, directory=False):
    info = path.lstat()
    if getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise FileNotFoundError
    if directory and stat.S_ISDIR(info.st_mode):
        return info
    if not directory and stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
        return info
    raise FileNotFoundError


def save_export(root: Path, title: str, save) -> Path:
    remaining_time()
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    _plain_stat(root, directory=True)
    managed = root / MANAGED_DIRECTORY
    managed.mkdir(mode=0o700, exist_ok=True)
    _plain_stat(managed, directory=True)

    while True:
        directory = managed / uuid4().hex
        try:
            directory.mkdir(mode=0o700)
            break
        except FileExistsError:
            remaining_time()

    destination = directory / attachment_name(title)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=directory, suffix=".tmp", delete=False) as handle:
            temporary = Path(handle.name)
            save(handle)
        with _storage_lock:
            remaining_time()
            temporary.replace(destination)
            try:
                remaining_time()
            except Exception:
                destination.unlink()
                raise
        return destination
    except BaseException:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
        directory.rmdir()
        raise


def _managed_file(directory: Path):
    _plain_stat(directory, directory=True)
    entries = list(directory.iterdir())
    if len(entries) != 1 or not DOCX_NAME.fullmatch(entries[0].name):
        raise FileNotFoundError
    path = entries[0]
    return path, _plain_stat(path)


def lease_export(root: Path, key: str, ttl: int):
    """Pin a validated path until its FileResponse finishes."""
    is_managed = EXPORT_ID.fullmatch(key)
    if not is_managed and not DOCX_NAME.fullmatch(key):
        raise ValueError("Invalid document ID.")
    with _storage_lock:
        _plain_stat(root, directory=True)
        if is_managed:
            managed = root / MANAGED_DIRECTORY
            _plain_stat(managed, directory=True)
            path, info = _managed_file(managed / key)
            if time.time() - info.st_mtime >= ttl:
                raise FileNotFoundError
        else:
            path = root / key
            info = _plain_stat(path)
        _active_downloads[path] += 1

    def release():
        with _storage_lock:
            _active_downloads[path] -= 1
            if not _active_downloads[path]:
                del _active_downloads[path]

    return path, info, release


def cleanup_expired(root: Path, ttl: int):
    """Remove only completed, expired files in the managed namespace."""
    managed = root / MANAGED_DIRECTORY
    with _storage_lock:
        try:
            _plain_stat(root, directory=True)
            _plain_stat(managed, directory=True)
            directories = list(managed.iterdir())
        except FileNotFoundError:
            return
        except OSError:
            logger.warning("Export cleanup could not inspect storage")
            return
        cutoff = time.time() - ttl
        for directory in directories:
            if not EXPORT_ID.fullmatch(directory.name):
                continue
            try:
                path, info = _managed_file(directory)
                if info.st_mtime <= cutoff and not _active_downloads[path]:
                    path.unlink()
                    directory.rmdir()
            except FileNotFoundError:
                continue
            except OSError:
                logger.warning("Export cleanup could not remove an artifact")
