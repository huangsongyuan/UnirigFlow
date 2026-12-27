from __future__ import annotations

import json
import struct
from pathlib import Path

JSON_CHUNK = 0x4E4F534A
BIN_CHUNK = 0x004E4942


def _pad(data: bytes, fill: bytes) -> bytes:
    return data + fill * ((4 - len(data) % 4) % 4)


def make_glb(gltf: dict, binary: bytes = b"") -> bytes:
    json_bytes = _pad(json.dumps(gltf).encode("utf-8"), b" ")
    chunks = struct.pack("<II", len(json_bytes), JSON_CHUNK) + json_bytes
    if binary:
        bin_bytes = _pad(binary, b"\x00")
        chunks += struct.pack("<II", len(bin_bytes), BIN_CHUNK) + bin_bytes
    return struct.pack("<III", 0x46546C67, 2, 12 + len(chunks)) + chunks


def rigged_gltf(
    weights_rows: list[tuple[float, float, float, float]],
    joints_rows: list[tuple[int, int, int, int]] | None = None,
    bone_names: tuple[str, ...] = ("root", "spine"),
    parents: dict[int, int] | None = None,
    joint_ids: list[int] | None = None,
) -> tuple[dict, bytes]:
    """Build a tiny skinned GLB: nodes = bones, one primitive with JOINTS_0/WEIGHTS_0."""
    n = len(bone_names)
    joints_rows = joints_rows or [(0, 0, 0, 0)] * len(weights_rows)
    nodes: list[dict] = [{"name": name} for name in bone_names]
    for child, parent in (parents or {}).items():
        nodes[parent].setdefault("children", []).append(child)

    weight_bytes = b"".join(struct.pack("<4f", *row) for row in weights_rows)
    joint_bytes = b"".join(struct.pack("<4B", *row) for row in joints_rows)
    joint_offset = len(weight_bytes)
    binary = weight_bytes + joint_bytes + b"\x00" * ((4 - len(joint_bytes) % 4) % 4)

    vertex_count = len(weights_rows)
    gltf = {
        "asset": {"version": "2.0"},
        "nodes": nodes,
        "skins": [{"joints": joint_ids if joint_ids is not None else list(range(n))}],
        "meshes": [{"primitives": [{"attributes": {"JOINTS_0": 1, "WEIGHTS_0": 0}}]}],
        "buffers": [{"byteLength": len(binary)}],
        "bufferViews": [
            {"buffer": 0, "byteOffset": 0, "byteLength": len(weight_bytes), "target": 34962},
            {"buffer": 0, "byteOffset": joint_offset, "byteLength": len(joint_bytes), "target": 34962},
        ],
        "accessors": [
            {"bufferView": 0, "componentType": 5126, "count": vertex_count, "type": "VEC4"},
            {"bufferView": 1, "componentType": 5121, "count": vertex_count, "type": "VEC4"},
        ],
    }
    return gltf, binary


def write_rigged_glb(path: Path, **kwargs) -> Path:
    gltf, binary = rigged_gltf(**kwargs)
    path.write_bytes(make_glb(gltf, binary))
    return path
