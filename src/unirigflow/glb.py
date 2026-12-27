"""Minimal, dependency-free GLB inspection (no Blender needed).

Parses the JSON chunk for the node/skin graph and reads JOINTS_0 / WEIGHTS_0
accessors from the BIN chunk to report weight quality. GLB only.
"""

from __future__ import annotations

import json
import re
import struct
from pathlib import Path
from typing import Any

from .errors import ToolError

_GLB_MAGIC = 0x46546C67
_CHUNK_JSON = 0x4E4F534A
_CHUNK_BIN = 0x004E4942

_COMPONENT = {
    5120: ("b", 1, 127.0),
    5121: ("B", 1, 255.0),
    5122: ("h", 2, 32767.0),
    5123: ("H", 2, 65535.0),
    5125: ("I", 4, 4294967295.0),
    5126: ("f", 4, None),
}
_TYPE_COUNT = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT2": 4, "MAT3": 9, "MAT4": 16}
_BAD_BONE_NAME = re.compile(r"\s")
_COMPRESSED_EXTENSIONS = ("KHR_draco_mesh_compression", "EXT_meshopt_compression")


def parse_glb(path: Path) -> tuple[dict[str, Any], bytes]:
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise ToolError("INPUT_INVALID", f"无法读取文件: {exc}") from exc
    if len(data) < 20:
        raise ToolError("INPUT_INVALID", "不是有效的 GLB：文件过短")
    head = data[:512].lstrip()
    if head.startswith(b"{"):
        raise ToolError(
            "INPUT_INVALID",
            "文件内容是文本 glTF JSON，不是二进制 GLB",
            hint="请在 Blender 中导出为 glTF Binary (.glb) 后重试",
        )
    if data.startswith(b"Kaydara FBX Binary") or head.startswith(b"; FBX") or b"FBXHeaderExtension" in data[:512]:
        raise ToolError(
            "INPUT_INVALID",
            "文件内容是 FBX，不是二进制 GLB",
            hint="请先运行 rig_character（支持 .fbx 输入）或 postprocess_rig 生成 GLB，再用 inspect_rig 检查",
        )
    magic, version, _length = struct.unpack_from("<III", data, 0)
    if magic != _GLB_MAGIC or version != 2:
        raise ToolError(
            "INPUT_INVALID",
            "不是有效的 GLB v2 文件（magic/version 不匹配）",
            hint="inspect_rig 目前只支持二进制 .glb；.gltf/.fbx/.obj 请先用 Blender 导出为 .glb",
        )
    offset = 12
    gltf: dict[str, Any] | None = None
    binary = b""
    while offset + 8 <= len(data):
        chunk_len, chunk_type = struct.unpack_from("<II", data, offset)
        chunk = data[offset + 8 : offset + 8 + chunk_len]
        offset += 8 + chunk_len
        if chunk_type == _CHUNK_JSON:
            try:
                gltf = json.loads(chunk.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise ToolError("INPUT_INVALID", f"GLB JSON 块损坏: {exc}") from exc
        elif chunk_type == _CHUNK_BIN:
            binary = chunk
    if gltf is None:
        raise ToolError("INPUT_INVALID", "GLB 缺少 JSON 块")
    return gltf, binary


def _read_accessor(gltf: dict[str, Any], binary: bytes, index: int) -> list[tuple[float, ...]]:
    accessor = gltf["accessors"][index]
    count = int(accessor["count"])
    ncomp = _TYPE_COUNT[accessor["type"]]
    fmt_char, size, norm_max = _COMPONENT[accessor["componentType"]]
    normalized = bool(accessor.get("normalized")) and norm_max is not None
    view = gltf["bufferViews"][accessor["bufferView"]]
    base = int(view.get("byteOffset", 0)) + int(accessor.get("byteOffset", 0))
    stride = int(view.get("byteStride", ncomp * size))
    out: list[tuple[float, ...]] = []
    unpack = struct.Struct("<" + fmt_char * ncomp).unpack_from
    for i in range(count):
        start = base + i * stride
        if start + ncomp * size > len(binary):
            raise ToolError("INPUT_INVALID", "GLB BIN 块长度不足，无法读取权重 accessor")
        values = unpack(binary, start)
        if normalized:
            values = tuple(v / norm_max for v in values)
        out.append(values)
    return out


def inspect_glb(path: Path, *, max_bones_listed: int = 200) -> dict[str, Any]:
    gltf, binary = parse_glb(path)
    nodes: list[dict[str, Any]] = gltf.get("nodes", [])
    skins: list[dict[str, Any]] = gltf.get("skins", [])
    meshes: list[dict[str, Any]] = gltf.get("meshes", [])
    issues: list[str] = []
    warnings: list[str] = []
    extensions = set(gltf.get("extensionsUsed") or []) | set(gltf.get("extensionsRequired") or [])
    compressed = sorted(extensions.intersection(_COMPRESSED_EXTENSIONS))
    if compressed:
        warnings.append(
            f"GLB 使用了压缩扩展 {', '.join(compressed)}；inspect_rig 无法解码压缩后的几何/权重，已跳过权重统计"
            "（可先用 Blender 导出未压缩 .glb 再检查）"
        )

    parent: dict[int, int] = {}
    for i, node in enumerate(nodes):
        for child in node.get("children", []):
            parent[child] = i

    joint_set: set[int] = set()
    root_bones: list[str] = []
    bone_names: list[str] = []
    for skin in skins:
        joints = [int(j) for j in skin.get("joints", [])]
        joint_set.update(joints)
        joint_set_local = set(joints)
        for j in joints:
            name = nodes[j].get("name", f"node_{j}") if 0 <= j < len(nodes) else f"node_{j}"
            bone_names.append(name)
            if parent.get(j) not in joint_set_local and name not in root_bones:
                root_bones.append(name)

    if not skins or not joint_set:
        issues.append("没有找到 skin/armature：模型未绑定或没有骨骼")

    bad_names = sorted({n for n in bone_names if _BAD_BONE_NAME.search(n)})
    if bad_names:
        warnings.append(f"{len(bad_names)} 个骨骼名包含空格，部分引擎可能不兼容: {', '.join(bad_names[:5])}")
    if len(root_bones) > 1:
        issues.append(f"存在 {len(root_bones)} 个根骨骼（建议单一 root）: {', '.join(root_bones[:8])}")
    elif len(root_bones) == 1 and root_bones[0] != "root":
        warnings.append(f"根骨骼名为 '{root_bones[0]}'，不是 'root'")

    vertex_count = 0
    unweighted = 0
    max_influences = 0
    bad_joint_refs = 0
    weight_stats_done = False
    for mesh in meshes if not compressed else []:
        for prim in mesh.get("primitives", []):
            attrs = prim.get("attributes", {})
            if "WEIGHTS_0" not in attrs or "JOINTS_0" not in attrs:
                continue
            try:
                weights = _read_accessor(gltf, binary, attrs["WEIGHTS_0"])
                joints = _read_accessor(gltf, binary, attrs["JOINTS_0"])
            except (KeyError, IndexError, struct.error):
                warnings.append("WEIGHTS_0/JOINTS_0 accessor 无法解析（可能使用 sparse 或压缩扩展），已跳过权重检查")
                continue
            weight_stats_done = True
            vertex_count += len(weights)
            for w_row, j_row in zip(weights, joints, strict=False):
                influences = sum(1 for w in w_row if w > 0.0)
                max_influences = max(max_influences, influences)
                if influences == 0:
                    unweighted += 1
                for w, j in zip(w_row, j_row, strict=False):
                    if w > 0.0 and (int(j) < 0 or int(j) >= len(nodes) or int(j) not in joint_set):
                        bad_joint_refs += 1

    if vertex_count and unweighted:
        issues.append(f"{unweighted}/{vertex_count} 个顶点没有任何权重")
    if max_influences > 4:
        issues.append(f"单顶点最大权重影响数为 {max_influences}（Godot 只取前 4 个）")
    if bad_joint_refs:
        issues.append(f"{bad_joint_refs} 个非零权重指向了不存在的骨骼索引")
    if not weight_stats_done and skins and not compressed:
        warnings.append("网格没有 WEIGHTS_0/JOINTS_0 属性")

    return {
        "ok": True,
        "path": str(path),
        "size_bytes": path.stat().st_size,
        "mesh_count": len(meshes),
        "skin_count": len(skins),
        "bone_count": len(bone_names),
        "root_bones": root_bones,
        "bone_names": bone_names[:max_bones_listed],
        "bones_truncated": max(0, len(bone_names) - max_bones_listed),
        "vertex_count": vertex_count,
        "unweighted_vertices": unweighted,
        "max_influences": max_influences,
        "extensions_used": sorted(extensions),
        "compressed": bool(compressed),
        "issues": issues,
        "warnings": warnings,
        "healthy": not issues,
    }
