import os
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from time import monotonic, time

import pytest
from docx import Document

from app import document
from app.export_storage import MANAGED_DIRECTORY, cleanup_expired, lease_export, save_export
from app.generation import GenerationDeadlineError, deadline


def test_concurrent_exports_with_identical_titles(tmp_path, monkeypatch):
    monkeypatch.setattr(document, "OUTPUT_DIR", tmp_path)
    ready = Barrier(4)

    def generate(index):
        ready.wait(timeout=5)
        return document.create_docx("Same title", "Report", f"Body {index}", [])

    with ThreadPoolExecutor(max_workers=4) as pool:
        paths = list(pool.map(generate, range(4)))

    assert len({path.parent.name for path in paths}) == 4
    for index, path in enumerate(paths):
        assert path.name == "Same_title.docx"
        assert [entry.name for entry in path.parent.iterdir()] == [path.name]
        assert f"Body {index}" in [paragraph.text for paragraph in Document(path).paragraphs]


def test_partial_docx_write_is_never_published(tmp_path):
    def broken_writer(handle):
        handle.write(b"partial")
        key = next((tmp_path / MANAGED_DIRECTORY).iterdir()).name
        with pytest.raises(FileNotFoundError):
            lease_export(tmp_path, key, ttl=60)
        raise OSError("disk failure")

    with pytest.raises(OSError, match="disk failure"):
        save_export(tmp_path, "Example", broken_writer)
    assert list((tmp_path / MANAGED_DIRECTORY).iterdir()) == []


def test_atomic_publish_failure_cleans_temp_file(tmp_path, monkeypatch):
    def fail_replace(self, destination):
        raise OSError("replace failed")

    monkeypatch.setattr(type(tmp_path), "replace", fail_replace)
    with pytest.raises(OSError, match="replace failed"):
        save_export(tmp_path, "Example", lambda handle: handle.write(b"docx"))
    assert list((tmp_path / MANAGED_DIRECTORY).iterdir()) == []


def test_export_that_finishes_writing_after_deadline_is_discarded(tmp_path):
    token = deadline.set(monotonic() + 60)
    try:
        def late_writer(handle):
            handle.write(b"docx")
            deadline.set(monotonic() - 1)

        with pytest.raises(GenerationDeadlineError):
            save_export(tmp_path, "Example", late_writer)
    finally:
        deadline.reset(token)

    assert list((tmp_path / MANAGED_DIRECTORY).iterdir()) == []


def test_expiration_preserves_legacy_and_unrecognized_files(tmp_path):
    expired = save_export(tmp_path, "Expired", lambda handle: handle.write(b"old"))
    fresh = save_export(tmp_path, "Fresh", lambda handle: handle.write(b"new"))
    legacy = tmp_path / "Legacy_20261027_060443.docx"
    legacy.write_bytes(b"legacy")
    unrecognized = tmp_path / MANAGED_DIRECTORY / "unrecognized"
    unrecognized.mkdir()
    unrelated = unrecognized / "Unrelated.docx"
    unrelated.write_bytes(b"unrelated")
    old = time() - 120
    for file in (expired, legacy, unrelated):
        os.utime(file, (old, old))

    with pytest.raises(FileNotFoundError):
        lease_export(tmp_path, expired.parent.name, ttl=60)
    cleanup_expired(tmp_path, ttl=60)
    assert not expired.parent.exists()
    assert fresh.read_bytes() == b"new"
    assert legacy.read_bytes() == b"legacy"
    assert unrelated.read_bytes() == b"unrelated"


def test_expiration_preserves_in_progress_download(tmp_path):
    path = save_export(tmp_path, "Report", lambda handle: handle.write(b"docx"))
    _, _, release = lease_export(tmp_path, path.parent.name, ttl=60)
    try:
        old = time() - 120
        os.utime(path, (old, old))
        cleanup_expired(tmp_path, ttl=60)
        assert path.is_file()
        with pytest.raises(FileNotFoundError):
            lease_export(tmp_path, path.parent.name, ttl=60)
    finally:
        release()
    cleanup_expired(tmp_path, ttl=60)
    assert not path.exists()
