"""Checks for the deterministic sample GLB generator used by smoke.sh and GPU tests."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

from unirigflow.glb import inspect_glb

ROOT = Path(__file__).resolve().parents[1]


def _load_make_sample():
    path = ROOT / "scripts" / "make_sample.py"
    spec = importlib.util.spec_from_file_location("unirigflow_make_sample_test", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_sample_glb_is_deterministic_and_unrigged(tmp_path):
    make_sample = _load_make_sample()
    first = tmp_path / "a.glb"
    second = tmp_path / "nested" / "b.glb"
    make_sample.write_sample_glb(first)
    make_sample.write_sample_glb(second)

    assert first.read_bytes() == second.read_bytes()
    assert make_sample.sample_glb_bytes() == first.read_bytes()
    assert first.stat().st_size > 1000

    report = inspect_glb(first)
    assert report["ok"] is True
    assert report["mesh_count"] == 1
    assert report["skin_count"] == 0
    assert report["bone_count"] == 0
    assert report["healthy"] is False
    assert any("未绑定" in issue for issue in report["issues"])


def test_sample_geometry_has_valid_indices(tmp_path):
    make_sample = _load_make_sample()
    positions, normals, faces = make_sample.build_sample_geometry()
    assert len(positions) == len(normals)
    assert len(positions) > 0 and len(faces) > 0
    assert all(0 <= idx < len(positions) for face in faces for idx in face)
    assert all(len(p) == 3 and all(abs(c) < 10 for c in p) for p in positions)
