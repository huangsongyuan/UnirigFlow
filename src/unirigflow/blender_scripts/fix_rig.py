"""Blender headless post-processing for rigged GLBs (run inside Blender, not CPython).

    blender --background --factory-startup --python-exit-code 3 \
        --python fix_rig.py -- --input rigged.glb --output fixed.glb --report report.json \
        [--root-name root] [--add-root auto|always|never] [--rename normalize|keep] \
        [--max-influences 4] [--weight-threshold 0.01]

Steps: import -> single root bone -> optional bone-name normalisation (vertex groups
follow the rename) -> weight cleanup (renormalise, drop tiny weights, cap influences,
remove empty groups) -> export GLB -> write JSON report.
"""

import argparse
import json
import re
import sys
import time
import traceback
from collections import Counter


def parse_args():
    argv = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
    p = argparse.ArgumentParser(prog="fix_rig.py")
    p.add_argument("--input", required=True)
    p.add_argument("--output", required=True)
    p.add_argument("--report", required=True)
    p.add_argument("--root-name", default="root")
    p.add_argument("--add-root", choices=("auto", "always", "never"), default="auto")
    p.add_argument("--rename", choices=("normalize", "keep"), default="normalize")
    p.add_argument("--max-influences", type=int, default=4)
    p.add_argument("--weight-threshold", type=float, default=0.01)
    return p.parse_args(argv)


def sanitize_name(name):
    cleaned = re.sub(r"[^A-Za-z0-9_.-]+", "_", name)
    cleaned = re.sub(r"_+", "_", cleaned).strip("._-")
    return cleaned or "bone"


def unique_names(names, reserved=()):
    """Map name -> unique sanitized name (only for names that change)."""
    clean = {n: sanitize_name(n) for n in names}
    # Names that are already clean keep their name; everything else yields to them.
    taken = set(reserved) | {n for n, c in clean.items() if n == c}
    mapping = {}
    for name in names:
        base = clean[name]
        if base == name:
            continue
        candidate = base
        n = 1
        while candidate in taken:
            n += 1
            candidate = f"{base}_{n}"
        mapping[name] = candidate
        taken.add(candidate)
    return mapping


def set_active(obj):
    import bpy

    for o in bpy.context.view_layer.objects:
        o.select_set(False)
    obj.hide_set(False)
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj


def ensure_root(arm_obj, root_name, add_root, warnings):
    """Ensure a single top-level bone called root_name. Returns (before, after, added, renames)."""
    import bpy

    set_active(arm_obj)
    bpy.ops.object.mode_set(mode="EDIT")
    try:
        ebs = arm_obj.data.edit_bones
        top = [b for b in ebs if b.parent is None]
        roots_before = [b.name for b in top]
        added = []
        renames = {}
        root_bone = next((b for b in top if b.name == root_name), None)

        if add_root == "never":
            pass
        elif root_bone is None and add_root == "auto" and len(top) == 1 and root_name not in ebs:
            # Single top bone with another name: rename it instead of adding a new bone.
            old = top[0].name
            top[0].name = root_name
            renames[old] = root_name
            root_bone = top[0]
        elif root_bone is None:
            new_bone = ebs.new(root_name)
            new_bone.head = (0.0, 0.0, 0.0)
            new_bone.tail = (0.0, 0.2, 0.0)
            new_bone.use_deform = False
            for bone in top:
                bone.parent = new_bone
                bone.use_connect = False
            added.append(root_name)
            root_bone = new_bone
        else:
            for bone in top:
                if bone is not root_bone:
                    bone.parent = root_bone
                    bone.use_connect = False
        top_after = [b.name for b in ebs if b.parent is None]
        return roots_before, top_after, added, renames
    finally:
        bpy.ops.object.mode_set(mode="OBJECT")


def rename_bones(arm_obj, rename_scheme):
    """Rename bones (if normalise) via temporary names to avoid collisions."""
    import bpy

    if rename_scheme != "normalize":
        return {}
    set_active(arm_obj)
    bpy.ops.object.mode_set(mode="EDIT")
    try:
        ebs = arm_obj.data.edit_bones
        old_names = [b.name for b in ebs]
        mapping = unique_names(old_names)
        mapping = {old: new for old, new in mapping.items() if old != new}
        if not mapping:
            return {}
        # Pass 1: move every renamed bone to a collision-free temporary name.
        for i, old in enumerate(mapping):
            ebs[old].name = f"__uf_tmp_{i}__"
        # Pass 2: apply final names (dict order matches the temporary names).
        for i, new in enumerate(mapping.values()):
            ebs[f"__uf_tmp_{i}__"].name = new
        return mapping
    finally:
        bpy.ops.object.mode_set(mode="OBJECT")


def rename_vertex_groups(mapping):
    """Make vertex groups follow bone renames so skinning survives the rename."""
    import bpy

    for obj in bpy.data.objects:
        if obj.type != "MESH":
            continue
        for group in obj.vertex_groups:
            new = mapping.get(group.name)
            if new:
                group.name = new


def clean_weights(obj, deform_names, max_influences, threshold):
    """Renormalise, threshold, cap influences and drop empty deform groups on one mesh."""
    import bmesh

    mesh = obj.data
    groups = list(obj.vertex_groups)
    bone_indices = {i for i, g in enumerate(groups) if g.name in deform_names}
    if not bone_indices:
        return {"vertices": len(mesh.vertices), "unweighted": len(mesh.vertices), "cleaned": 0, "influences_removed": 0, "max_influences": 0, "empty_groups_removed": 0}

    bm = bmesh.new()
    bm.from_mesh(mesh)
    layer = bm.verts.layers.deform.verify()
    unweighted = 0
    cleaned = 0
    influences_removed = 0
    max_after = 0

    for vert in bm.verts:
        dv = vert[layer]
        current = {gi: w for gi, w in dv.items() if gi in bone_indices}
        positive = {gi: w for gi, w in current.items() if w > 0.0}
        if not positive:
            unweighted += 1
            for gi in list(current.keys()):
                del dv[gi]
            continue
        total = sum(positive.values())
        norm = {gi: w / total for gi, w in positive.items()}
        kept = {gi: w for gi, w in norm.items() if w >= threshold}
        if not kept:
            kept = {max(norm, key=norm.get): 1.0}
        if len(kept) > max_influences:
            kept = dict(sorted(kept.items(), key=lambda kv: -kv[1])[:max_influences])
        s = sum(kept.values())
        kept = {gi: w / s for gi, w in kept.items()}

        dropped = [gi for gi in current if gi not in kept]
        changed = any(current.get(gi, 0.0) > 0.0 for gi in dropped)
        if not changed:
            changed = any(abs(current.get(gi, 0.0) - w) > 1e-4 for gi, w in kept.items())
        if changed:
            cleaned += 1
        influences_removed += sum(1 for gi in dropped if current.get(gi, 0.0) > 0.0)
        for gi in dropped:
            del dv[gi]
        for gi, w in kept.items():
            dv[gi] = w
        max_after = max(max_after, len(kept))

    bm.to_mesh(mesh)
    bm.free()
    mesh.update()

    used = set()
    for vert in mesh.vertices:
        for g in vert.groups:
            if g.weight > 0.0:
                used.add(g.group)
    empty = sorted((i for i in bone_indices if i not in used), reverse=True)
    for i in empty:
        obj.vertex_groups.remove(obj.vertex_groups[i])

    return {
        "vertices": len(mesh.vertices),
        "unweighted": unweighted,
        "cleaned": cleaned,
        "influences_removed": influences_removed,
        "max_influences": max_after,
        "empty_groups_removed": len(empty),
    }


def export_glb(path):
    import bpy

    kwargs = dict(
        filepath=path,
        export_format="GLB",
        use_selection=False,
        export_apply=False,
        export_skins=True,
        export_animations=False,
        export_yup=True,
    )
    try:
        bpy.ops.export_scene.gltf(**kwargs)
    except TypeError:
        # Be tolerant of exporter argument changes across Blender versions.
        bpy.ops.export_scene.gltf(filepath=path, export_format="GLB")


def process(args, report):
    import bpy

    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=args.input)

    warnings = report["warnings"]
    armatures = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    # Blender's glTF importer may add a helper mesh as a bone custom shape (e.g. Icosphere).
    # It is not part of the exported model, so exclude it from weight statistics/warnings.
    bone_shapes = {
        pb.custom_shape for arm in armatures for pb in arm.pose.bones if pb.custom_shape is not None
    }
    meshes = [o for o in bpy.data.objects if o.type == "MESH" and o not in bone_shapes]
    if not armatures:
        warnings.append("没有找到 armature：输入模型可能未绑定，仅原样导出")
    if not meshes:
        warnings.append("没有找到 mesh")

    for arm in armatures:
        before, after, added, renames = ensure_root(arm, args.root_name, args.add_root, warnings)
        report["roots_before"].update({arm.name: before})
        report["roots_after"].update({arm.name: after})
        report["bones_added"].extend(added)
        if renames:
            rename_vertex_groups(renames)
            report["renames"].update(renames)
            report["bones_renamed"] += len(renames)

        bone_map = rename_bones(arm, args.rename)
        if bone_map:
            rename_vertex_groups(bone_map)
            report["renames"].update(bone_map)
            report["bones_renamed"] += len(bone_map)

    # Keep the rename map in the report bounded.
    if len(report["renames"]) > 200:
        report["renames"] = dict(list(report["renames"].items())[:200])
        report["renames_truncated"] = True

    all_bones = {b.name for arm in armatures for b in arm.data.bones}
    report["bone_count"] = len(all_bones)
    report["armature_count"] = len(armatures)
    report["root_bones_after"] = sorted(
        b.name for arm in armatures for b in arm.data.bones if b.parent is None
    )

    totals = Counter()
    per_mesh = {}
    for obj in meshes:
        stats = clean_weights(obj, all_bones, args.max_influences, args.weight_threshold)
        per_mesh[obj.name] = stats
        for key, value in stats.items():
            if key == "max_influences":
                totals[key] = max(totals[key], value)
            else:
                totals[key] += value
    report["mesh_count"] = len(meshes)
    report["weights"] = {
        "vertices": totals["vertices"],
        "unweighted": totals["unweighted"],
        "cleaned": totals["cleaned"],
        "influences_removed": totals["influences_removed"],
        "max_influences_after": totals["max_influences"],
        "empty_groups_removed": totals["empty_groups_removed"],
    }
    report["meshes"] = per_mesh

    if report["weights"]["unweighted"]:
        warnings.append(f"{report['weights']['unweighted']} 个顶点没有任何权重")
    if len(report["root_bones_after"]) > 1:
        warnings.append(f"处理后仍有多个根骨骼: {', '.join(report['root_bones_after'][:8])}")

    export_glb(args.output)


def main():
    args = parse_args()
    started = time.monotonic()
    report = {
        "ok": False,
        "armature_count": 0,
        "mesh_count": 0,
        "bone_count": 0,
        "roots_before": {},
        "roots_after": {},
        "root_bones_after": [],
        "bones_added": [],
        "bones_renamed": 0,
        "renames": {},
        "weights": {},
        "meshes": {},
        "warnings": [],
    }
    try:
        process(args, report)
        report["ok"] = True
    except Exception as exc:  # noqa: BLE001 - report then let Blender exit non-zero
        report["error"] = f"{type(exc).__name__}: {exc}"
        report["traceback"] = traceback.format_exc()[-3000:]
        raise
    finally:
        report["duration_s"] = round(time.monotonic() - started, 2)
        with open(args.report, "w", encoding="utf-8") as fh:
            json.dump(report, fh, ensure_ascii=False, indent=2)
    print(json.dumps({k: report[k] for k in ("ok", "bone_count", "root_bones_after", "bones_added", "weights")}, ensure_ascii=False))


if __name__ == "__main__":
    main()
