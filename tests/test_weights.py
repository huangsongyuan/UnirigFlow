"""Unit tests for pinned weight specs, offline HF cache layout and fetch_weights.py."""

from __future__ import annotations

import hashlib
import importlib.util
import sys
from pathlib import Path

import pytest

from unirigflow import weights
from unirigflow.config import settings_from_env
from unirigflow.weights import (
    HUGGINGFACE_REVISION,
    OPT_REVISION,
    UNIRIG_COMMIT,
    WeightFile,
    blob_path,
    cached_path,
    is_cached,
    missing_weights,
    place_verified_file,
    refs_main_path,
    sha256_file,
    snapshot_path,
    total_download_bytes,
    weights_present,
)

ROOT = Path(__file__).resolve().parents[1]


def _load_fetch_module():
    name = "unirigflow_fetch_weights"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / "fetch_weights.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _tiny_entry(content: bytes, *, filename: str = "weights/model.bin", revision: str = "rev1") -> WeightFile:
    return WeightFile(
        repo_id="test/repo",
        revision=revision,
        filename=filename,
        size=len(content),
        sha256=hashlib.sha256(content).hexdigest(),
        label="tiny test file",
    )


def test_pins_are_fixed_constants():
    assert UNIRIG_COMMIT == "6793c6640ff01c8fb389f3993434124bb43d2933"
    assert HUGGINGFACE_REVISION == "36842e2b5947e9e60f89275b83208c8e74071c63"
    assert OPT_REVISION == "08ab08cc4b72ff5593870b5d527cf4230323703c"
    assert len(weights.WEIGHT_FILES) == 3
    assert all(entry.required for entry in weights.WEIGHT_FILES)
    assert all(len(entry.sha256) == 64 for entry in weights.WEIGHT_FILES)


def test_weight_file_url_uses_endpoint(monkeypatch):
    entry = WeightFile(
        repo_id="org/repo",
        revision="abc123",
        filename="a/b/model ckpt.bin",
        size=1,
        sha256="0" * 64,
        label="x",
    )
    monkeypatch.delenv("HF_ENDPOINT", raising=False)
    assert entry.url() == "https://huggingface.co/org/repo/resolve/abc123/a/b/model%20ckpt.bin"
    monkeypatch.setenv("HF_ENDPOINT", "https://hf-mirror.com/")
    assert entry.url() == "https://hf-mirror.com/org/repo/resolve/abc123/a/b/model%20ckpt.bin"
    assert entry.url("https://example.test") == "https://example.test/org/repo/resolve/abc123/a/b/model%20ckpt.bin"
    assert entry.key == "org/repo/a/b/model ckpt.bin"
    assert entry.basename == "model ckpt.bin"


def test_sha256_file_streams_chunks(tmp_path):
    path = tmp_path / "data.bin"
    data = b"unirigflow" * 1000
    path.write_bytes(data)
    assert sha256_file(path, chunk_size=7) == hashlib.sha256(data).hexdigest()


def test_place_verified_file_builds_hf_cache_layout(settings):
    data = b"hello weights"
    entry = _tiny_entry(data)
    verified = settings.data_dir / "verified.part"
    verified.write_bytes(data)

    snapshot = place_verified_file(settings, entry, verified)

    assert snapshot == snapshot_path(settings.hf_home, entry)
    assert snapshot.is_file() and snapshot.read_bytes() == data
    assert blob_path(settings.hf_home, entry).read_bytes() == data
    assert not verified.exists()
    assert refs_main_path(settings.hf_home, entry.repo_id).read_text(encoding="utf-8") == entry.revision + "\n"
    assert cached_path(settings, entry) == snapshot
    assert is_cached(settings, entry)
    assert is_cached(settings, entry, verify_hash=True)


def test_is_cached_checks_size_and_optional_hash(settings, tmp_path):
    data = b"hello weights"
    entry = _tiny_entry(data)
    verified = tmp_path / "verified.part"
    verified.write_bytes(data)
    place_verified_file(settings, entry, verified)

    assert is_cached(settings, entry)
    # Same-size corruption passes the cheap check but fails verify_hash=True.
    snapshot = cached_path(settings, entry)
    snapshot.unlink()
    snapshot.write_bytes(b"HELLO WEIGHTS")
    assert is_cached(settings, entry)
    assert not is_cached(settings, entry, verify_hash=True)

    snapshot.unlink()
    snapshot.write_bytes(b"short")
    assert not is_cached(settings, entry)


def test_missing_weights_and_weights_present(settings, tmp_path, monkeypatch):
    first_data = b"first"
    second_data = b"second"
    first = _tiny_entry(first_data, filename="a/first.bin")
    second = _tiny_entry(second_data, filename="b/second.bin")
    monkeypatch.setattr(weights, "WEIGHT_FILES", (first, second))

    assert missing_weights(settings) == [first, second]
    assert weights_present(settings) is False

    tmp_file = tmp_path / "first.part"
    tmp_file.write_bytes(first_data)
    place_verified_file(settings, first, tmp_file)
    assert missing_weights(settings) == [second]
    assert weights_present(settings) is False

    tmp_file = tmp_path / "second.part"
    tmp_file.write_bytes(second_data)
    place_verified_file(settings, second, tmp_file)
    assert missing_weights(settings) == []
    assert weights_present(settings) is True
    assert total_download_bytes((first, second)) == len(first_data) + len(second_data)


def test_empty_repo_cache_is_not_ready(settings):
    assert missing_weights(settings) == list(weights.WEIGHT_FILES)
    assert weights_present(settings) is False
    assert total_download_bytes() == sum(entry.size for entry in weights.WEIGHT_FILES)


def test_fetch_entry_verifies_size_and_sha(settings, tmp_path, monkeypatch):
    fetch_weights = _load_fetch_module()
    data = b"payload-123"
    entry = _tiny_entry(data)

    monkeypatch.setattr(fetch_weights, "download_file", lambda url, dest: dest.write_bytes(b"corrupted!!"))
    with pytest.raises(ValueError, match="sha256"):
        fetch_weights.fetch_entry(settings, entry)
    assert not cached_path(settings, entry).exists()
    downloads = settings.hf_home / ".downloads"
    assert not downloads.exists() or not any(downloads.iterdir())

    seen_urls = []

    def fake_download(url, dest):
        seen_urls.append(url)
        dest.write_bytes(data)

    monkeypatch.setattr(fetch_weights, "download_file", fake_download)
    assert fetch_weights.fetch_entry(settings, entry) is True
    assert cached_path(settings, entry).read_bytes() == data
    assert seen_urls == [entry.url()]


def test_fetch_weights_check_mode(tmp_path, monkeypatch, capsys):
    fetch_weights = _load_fetch_module()
    data = b"tiny-config"
    entry = _tiny_entry(data, filename="config.json")
    monkeypatch.setattr(fetch_weights, "WEIGHT_FILES", (entry,))
    monkeypatch.setenv("UNIRIGFLOW_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("HF_ENDPOINT", raising=False)

    assert fetch_weights.main(["--check"]) == 1
    err = capsys.readouterr().err
    assert "config.json" in err

    settings = settings_from_env()
    part = tmp_path / "part"
    part.write_bytes(data)
    place_verified_file(settings, entry, part)

    assert fetch_weights.main(["--check"]) == 0
    out = capsys.readouterr().out
    assert "sha256 校验" in out
    assert fetch_weights.main([]) == 0


def test_fetch_weights_declines_prompt(tmp_path, monkeypatch, capsys):
    fetch_weights = _load_fetch_module()
    data = b"tiny-config"
    entry = _tiny_entry(data, filename="config.json")
    monkeypatch.setattr(fetch_weights, "WEIGHT_FILES", (entry,))
    monkeypatch.setenv("UNIRIGFLOW_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(fetch_weights, "_confirm", lambda: False)

    assert fetch_weights.main([]) == 1
    err = capsys.readouterr().err
    assert "已取消" in err
    assert not cached_path(settings_from_env(), entry).exists()


def test_place_verified_file_replaces_stale_cache(settings, tmp_path):
    old = b"old"
    entry = _tiny_entry(old, revision="r1")
    part = tmp_path / "old.part"
    part.write_bytes(old)
    place_verified_file(settings, entry, part)

    new = b"new-content"
    new_entry = _tiny_entry(new, revision="r2")
    part2 = tmp_path / "new.part"
    part2.write_bytes(new)
    snapshot = place_verified_file(settings, new_entry, part2)

    assert snapshot.read_bytes() == new
    assert snapshot == snapshot_path(settings.hf_home, new_entry)
    assert refs_main_path(settings.hf_home, entry.repo_id).read_text(encoding="utf-8").strip() == "r2"
    assert snapshot.parent.parent.name == "r2"
