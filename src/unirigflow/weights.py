"""Pinned UniRig / HuggingFace artifacts and the local offline HF cache.

The runtime tools never download anything. `scripts/fetch_weights.py` uses the
specs below to download the exact pinned revision, verify every file's sha256 and
materialise a plain HuggingFace cache (`<data_dir>/models/hf`) that
`huggingface_hub` / `transformers` can read with offline mode enabled.

No model weights are stored in or distributed with this repository.
"""

from __future__ import annotations

import contextlib
import hashlib
import os
import shutil
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote

from .config import Settings

UNIRIG_REPO_URL = "https://github.com/VAST-AI-Research/UniRig.git"
UNIRIG_COMMIT = "6793c6640ff01c8fb389f3993434124bb43d2933"

HUGGINGFACE_REPO = "VAST-AI/UniRig"
HUGGINGFACE_REVISION = "36842e2b5947e9e60f89275b83208c8e74071c63"

OPT_REPO = "facebook/opt-350m"
OPT_REVISION = "08ab08cc4b72ff5593870b5d527cf4230323703c"

DEFAULT_HF_ENDPOINT = "https://huggingface.co"


@dataclass(frozen=True)
class WeightFile:
    """One immutable upstream file pinned by revision, size and sha256."""

    repo_id: str
    revision: str
    filename: str
    size: int
    sha256: str
    label: str
    required: bool = True

    @property
    def key(self) -> str:
        return f"{self.repo_id}/{self.filename}"

    @property
    def basename(self) -> str:
        return self.filename.rsplit("/", 1)[-1]

    def url(self, endpoint: str | None = None) -> str:
        base = (endpoint or os.environ.get("HF_ENDPOINT") or DEFAULT_HF_ENDPOINT).rstrip("/")
        return f"{base}/{self.repo_id}/resolve/{self.revision}/{quote(self.filename, safe='/')}"


# Required for the quick-inference skeleton (AR) + skin pipeline.
SKELETON_WEIGHTS = WeightFile(
    repo_id=HUGGINGFACE_REPO,
    revision=HUGGINGFACE_REVISION,
    filename="skeleton/articulation-xl_quantization_256/model.ckpt",
    size=1439617174,
    sha256="d8cf9b42d56e7bc316d293597ecf8c4c39a8631cdd44a261ecf388242fabd0f4",
    label="UniRig skeleton checkpoint",
)
SKIN_WEIGHTS = WeightFile(
    repo_id=HUGGINGFACE_REPO,
    revision=HUGGINGFACE_REVISION,
    filename="skin/articulation-xl/model.ckpt",
    size=4375464854,
    sha256="9d40cf42fb9d4c10d8b373d9f4f557c6fbbc5ebacae7ae6b3dce5a0d8a18bc33",
    label="UniRig skin checkpoint",
)
# `src/model/unirig_ar.py` calls AutoConfig.from_pretrained("facebook/opt-350m");
# only config.json is needed (the model weights come from the UniRig checkpoint).
OPT_CONFIG = WeightFile(
    repo_id=OPT_REPO,
    revision=OPT_REVISION,
    filename="config.json",
    size=644,
    sha256="3ec75df0e166476e342cf95226ba775d8155449a7b1e430728b3ca26b425e4ab",
    label="facebook/opt-350m config (OPT backbone hyper-parameters)",
)

WEIGHT_FILES: tuple[WeightFile, ...] = (SKELETON_WEIGHTS, SKIN_WEIGHTS, OPT_CONFIG)


def repo_cache_dir(hf_home: Path, repo_id: str) -> Path:
    """Directory huggingface_hub uses for a model repo (models--org--name)."""
    return Path(hf_home) / "hub" / ("models--" + repo_id.replace("/", "--"))


def blob_path(hf_home: Path, entry: WeightFile) -> Path:
    return repo_cache_dir(hf_home, entry.repo_id) / "blobs" / entry.sha256


def snapshot_path(hf_home: Path, entry: WeightFile) -> Path:
    return repo_cache_dir(hf_home, entry.repo_id) / "snapshots" / entry.revision / entry.filename


def refs_main_path(hf_home: Path, repo_id: str) -> Path:
    return repo_cache_dir(hf_home, repo_id) / "refs" / "main"


def cached_path(settings: Settings, entry: WeightFile) -> Path:
    return snapshot_path(settings.hf_home, entry)


def sha256_file(path: Path, *, chunk_size: int = 8 * 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        while True:
            chunk = handle.read(chunk_size)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def is_cached(settings: Settings, entry: WeightFile, *, verify_hash: bool = False) -> bool:
    """Cheap readiness check (exists + exact size); optionally re-hash the file."""
    path = cached_path(settings, entry)
    try:
        if not path.is_file() or path.stat().st_size != entry.size:
            return False
    except OSError:
        return False
    if verify_hash:
        try:
            return sha256_file(path) == entry.sha256
        except OSError:
            return False
    return True


def missing_weights(settings: Settings) -> list[WeightFile]:
    """Required pinned files that are absent or have the wrong size (no hashing)."""
    return [entry for entry in WEIGHT_FILES if entry.required and not is_cached(settings, entry)]


def weights_present(settings: Settings) -> bool:
    return not missing_weights(settings)


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)
    finally:
        with contextlib.suppress(OSError):
            tmp.unlink(missing_ok=True)


def write_ref_main(hf_home: Path, repo_id: str, revision: str) -> None:
    """Write refs/main so hf_hub_download without a revision resolves our pinned sha."""
    _atomic_write_text(refs_main_path(hf_home, repo_id), revision + "\n")


def _link_or_copy(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        if dst.is_symlink() or dst.exists():
            dst.unlink()
    except OSError:
        pass
    try:
        os.symlink(os.path.relpath(src, dst.parent), dst)
        return
    except OSError:
        pass
    try:
        os.link(src, dst)
        return
    except OSError:
        pass
    shutil.copy2(src, dst)


def place_verified_file(settings: Settings, entry: WeightFile, verified_path: Path) -> Path:
    """Move an already sha256-verified file into the HF cache and update refs/main.

    Layout matches huggingface_hub: blobs/<sha256>, snapshots/<revision>/<filename>
    pointing at the blob, and refs/main holding the pinned revision.
    """
    hf_home = settings.hf_home
    blob = blob_path(hf_home, entry)
    blob.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.replace(verified_path, blob)
    except OSError:
        shutil.move(str(verified_path), str(blob))
    snapshot = snapshot_path(hf_home, entry)
    _link_or_copy(blob, snapshot)
    write_ref_main(hf_home, entry.repo_id, entry.revision)
    return snapshot


def total_download_bytes(entries: list[WeightFile] | tuple[WeightFile, ...] = WEIGHT_FILES) -> int:
    return sum(entry.size for entry in entries)
