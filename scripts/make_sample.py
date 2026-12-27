#!/usr/bin/env python3
"""Generate a small unrigged humanoid-ish GLB for smoke tests / demos (stdlib only).

Usage: .venv/bin/python scripts/make_sample.py [output.glb]

The mesh is intentionally simple (several fused ellipsoids) so it is tiny and
never touches the network. It is NOT a quality benchmark for UniRig; it only
gives `scripts/smoke.sh` and the GPU test a deterministic model to bind.
"""

from __future__ import annotations

import argparse
import json
import math
import struct
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = REPO_ROOT / "workspace" / "sample.glb"

# (center xyz, radii xyz) in a Y-up 1.8 m tall figure.
_PARTS = [
    ((0.0, 1.55, 0.0), (0.16, 0.19, 0.16)),   # head
    ((0.0, 1.14, 0.0), (0.24, 0.30, 0.15)),   # torso
    ((0.0, 0.86, 0.0), (0.20, 0.15, 0.14)),   # hips
    ((-0.40, 1.18, 0.0), (0.30, 0.085, 0.085)),  # left arm
    ((0.40, 1.18, 0.0), (0.30, 0.085, 0.085)),   # right arm
    ((-0.12, 0.42, 0.0), (0.10, 0.44, 0.10)),  # left leg
    ((0.12, 0.42, 0.0), (0.10, 0.44, 0.10)),   # right leg
]


def _ellipsoid(center, radii, segments=16, rings=10):
    cx, cy, cz = center
    rx, ry, rz = radii
    positions = []
    normals = []
    for i in range(rings + 1):
        phi = math.pi * i / rings
        sp, cp = math.sin(phi), math.cos(phi)
        for j in range(segments):
            theta = 2.0 * math.pi * j / segments
            nx, ny, nz = sp * math.cos(theta), cp, sp * math.sin(theta)
            positions.append((cx + nx * rx, cy + ny * ry, cz + nz * rz))
            # Outward normal of an ellipsoid: (p - c) / r^2, normalised.
            gx, gy, gz = nx / rx, ny / ry, nz / rz
            length = math.sqrt(gx * gx + gy * gy + gz * gz) or 1.0
            normals.append((gx / length, gy / length, gz / length))
    faces = []
    for i in range(rings):
        for j in range(segments):
            a = i * segments + j
            b = i * segments + (j + 1) % segments
            c = (i + 1) * segments + j
            d = (i + 1) * segments + (j + 1) % segments
            if i == 0:
                faces.append((a, c, d))
            elif i == rings - 1:
                faces.append((a, c, b))
            else:
                faces.extend(((a, b, c), (b, d, c)))
    return positions, normals, faces


def build_sample_geometry():
    positions: list[tuple[float, float, float]] = []
    normals: list[tuple[float, float, float]] = []
    faces: list[tuple[int, int, int]] = []
    for center, radii in _PARTS:
        p, n, f = _ellipsoid(center, radii)
        offset = len(positions)
        positions.extend(p)
        normals.extend(n)
        faces.extend((a + offset, b + offset, c + offset) for a, b, c in f)
    # Fix winding so every triangle agrees with the analytic vertex normals.
    fixed = []
    for a, b, c in faces:
        pa, pb, pc = positions[a], positions[b], positions[c]
        u = (pb[0] - pa[0], pb[1] - pa[1], pb[2] - pa[2])
        v = (pc[0] - pa[0], pc[1] - pa[1], pc[2] - pa[2])
        nx = u[1] * v[2] - u[2] * v[1]
        ny = u[2] * v[0] - u[0] * v[2]
        nz = u[0] * v[1] - u[1] * v[0]
        if nx * nx + ny * ny + nz * nz < 1e-12:
            continue
        sx = normals[a][0] + normals[b][0] + normals[c][0]
        sy = normals[a][1] + normals[b][1] + normals[c][1]
        sz = normals[a][2] + normals[b][2] + normals[c][2]
        if nx * sx + ny * sy + nz * sz < 0:
            b, c = c, b
        fixed.append((a, b, c))
    return positions, normals, fixed


def sample_glb_bytes() -> bytes:
    positions, normals, faces = build_sample_geometry()
    pos_bytes = b"".join(struct.pack("<3f", *p) for p in positions)
    nrm_bytes = b"".join(struct.pack("<3f", *n) for n in normals)
    idx_bytes = b"".join(struct.pack("<3H", *f) for f in faces)
    binary = pos_bytes + nrm_bytes
    if len(binary) % 4:
        binary += b"\x00" * (4 - len(binary) % 4)
    idx_offset = len(binary)
    binary += idx_bytes
    if len(binary) % 4:
        binary += b"\x00" * (4 - len(binary) % 4)

    mins = [min(p[i] for p in positions) for i in range(3)]
    maxs = [max(p[i] for p in positions) for i in range(3)]
    gltf = {
        "asset": {"version": "2.0", "generator": "unirigflow make_sample.py"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"name": "SampleCharacter", "mesh": 0}],
        "meshes": [
            {
                "name": "SampleCharacter",
                "primitives": [{"attributes": {"POSITION": 0, "NORMAL": 1}, "indices": 2}],
            }
        ],
        "buffers": [{"byteLength": len(binary)}],
        "bufferViews": [
            {"buffer": 0, "byteOffset": 0, "byteLength": len(pos_bytes), "target": 34962},
            {"buffer": 0, "byteOffset": len(pos_bytes), "byteLength": len(nrm_bytes), "target": 34962},
            {"buffer": 0, "byteOffset": idx_offset, "byteLength": len(idx_bytes), "target": 34963},
        ],
        "accessors": [
            {
                "bufferView": 0,
                "componentType": 5126,
                "count": len(positions),
                "type": "VEC3",
                "min": mins,
                "max": maxs,
            },
            {"bufferView": 1, "componentType": 5126, "count": len(normals), "type": "VEC3"},
            {"bufferView": 2, "componentType": 5123, "count": len(faces) * 3, "type": "SCALAR"},
        ],
    }
    json_bytes = json.dumps(gltf, separators=(",", ":")).encode("utf-8")
    json_bytes += b" " * ((4 - len(json_bytes) % 4) % 4)
    chunks = struct.pack("<II", len(json_bytes), 0x4E4F534A) + json_bytes
    chunks += struct.pack("<II", len(binary), 0x004E4942) + binary
    return struct.pack("<III", 0x46546C67, 2, 12 + len(chunks)) + chunks


def write_sample_glb(path: Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(sample_glb_bytes())
    return path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="生成冒烟测试用的简单未绑定 GLB 示例模型")
    parser.add_argument("output", nargs="?", default=str(DEFAULT_OUTPUT), help="输出路径 (默认 workspace/sample.glb)")
    args = parser.parse_args(argv)
    out = write_sample_glb(Path(args.output))
    print(f"示例模型已生成: {out} ({out.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
