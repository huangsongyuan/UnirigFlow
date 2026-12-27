"""Integration tests: real Blender, no GPU. Skipped when Blender is not installed."""

import json
from pathlib import Path

import pytest

from unirigflow.glb import inspect_glb
from unirigflow.safety import find_blender, run_process
from unirigflow.tools import postprocess as postprocess_tool

pytestmark = pytest.mark.blender

GEN_SCRIPT = r'''
import sys
import bpy

out = sys.argv[sys.argv.index("--") + 1]
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.mesh.primitive_cube_add(size=1.0)
cube = bpy.context.active_object
cube.name = "Cube"

arm_data = bpy.data.armatures.new("Rig")
arm = bpy.data.objects.new("Rig", arm_data)
bpy.context.collection.objects.link(arm)
bpy.context.view_layer.objects.active = arm
bpy.ops.object.mode_set(mode="EDIT")
b1 = arm_data.edit_bones.new("Armature")
b1.head = (0, 0, 0); b1.tail = (0, 0, 0.5)
b2 = arm_data.edit_bones.new("Upper Arm")
b2.head = (0, 0, 0.5); b2.tail = (0, 0, 1.0); b2.parent = b1
b3 = arm_data.edit_bones.new("Hand.L")
b3.head = (0, 0, 1.0); b3.tail = (0, 0, 1.5); b3.parent = b2
bpy.ops.object.mode_set(mode="OBJECT")

g1 = cube.vertex_groups.new(name="Armature")
g2 = cube.vertex_groups.new(name="Upper Arm")
g3 = cube.vertex_groups.new(name="Hand.L")
for i, _v in enumerate(cube.data.vertices):
    if i % 4 == 0:
        g1.add([i], 0.50, "REPLACE"); g2.add([i], 0.49, "REPLACE"); g3.add([i], 0.008, "REPLACE")
    else:
        g1.add([i], 1.0, "REPLACE")

mod = cube.modifiers.new("Armature", "ARMATURE")
mod.object = arm
cube.parent = arm
bpy.ops.export_scene.gltf(filepath=out, export_format="GLB", export_animations=False)
'''


UNRIGGED_SCRIPT = r'''
import sys
import bpy

out = sys.argv[sys.argv.index("--") + 1]
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.mesh.primitive_cube_add(size=1.0)
bpy.context.active_object.name = "LooseCube"
bpy.ops.export_scene.gltf(filepath=out, export_format="GLB", export_animations=False)
'''


@pytest.fixture(scope="session")
def blender():
    exe = find_blender(None)
    if exe is None:
        pytest.skip("Blender not installed")
    return exe


def _run_gen(blender, script: Path, target: Path, timeout: int = 180):
    completed = run_process(
        [
            str(blender),
            "--background",
            "--factory-startup",
            "--python-exit-code",
            "3",
            "--python",
            str(script),
            "--",
            str(target),
        ],
        timeout=timeout,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert target.is_file() and target.stat().st_size > 0


@pytest.fixture(scope="session")
def sample_glb(blender, tmp_path_factory):
    tmp = tmp_path_factory.mktemp("blender_sample")
    script = tmp / "gen_sample.py"
    script.write_text(GEN_SCRIPT, encoding="utf-8")
    target = tmp / "sample.glb"
    _run_gen(blender, script, target)
    return target.read_bytes()


def _postprocess(ctx, input_name, output_name, options):
    params = postprocess_tool.make_params(input_name, output_name, options)
    return postprocess_tool.run_postprocess(ctx, params)


def test_postprocess_end_to_end_with_real_blender(ctx, sample_glb):
    ws = ctx.settings.workspace
    sample = ws / "sample.glb"
    sample.write_bytes(sample_glb)

    before = inspect_glb(sample)
    assert before["bone_count"] == 3

    params = postprocess_tool.make_params("sample.glb", None, None)
    events = []
    result = postprocess_tool.run_postprocess(ctx, params, progress=lambda f, m: events.append((f, m)))

    fractions = [f for f, _ in events]
    assert fractions == sorted(fractions)
    assert fractions[0] == 0.0 and fractions[-1] == 1.0
    assert any("Blender" in (m or "") for _, m in events)

    out = ctx.settings.out_dir / "sample_godot.glb"
    assert result["ok"] is True
    assert result["output_path"] == str(out)
    assert out.is_file() and out.stat().st_size > 0
    assert (ctx.settings.out_dir / "sample_godot_report.json").is_file()

    report = result["report"]
    assert report["ok"] is True
    assert report["root_bones_after"] == ["root"], report
    assert report["renames"].get("Armature") == "root"
    assert report["renames"].get("Upper Arm") == "Upper_Arm"
    assert report["weights"]["cleaned"] >= 1, report["weights"]

    after = inspect_glb(out)
    assert after["bone_count"] == 3
    assert after["root_bones"] == ["root"]
    assert after["healthy"] is True, after["issues"]
    assert after["max_influences"] <= 2


def test_add_root_always_creates_new_root_with_custom_name(ctx, sample_glb):
    (ctx.settings.workspace / "sample.glb").write_bytes(sample_glb)
    result = _postprocess(ctx, "sample.glb", "always_root", {"add_root": "always", "root_name": "rig_root"})
    report = result["report"]
    assert report["ok"] is True
    assert report["bones_added"] == ["rig_root"]
    assert report["root_bones_after"] == ["rig_root"], report
    assert report["bone_count"] == 4
    after = inspect_glb(Path(result["output_path"]))
    assert after["bone_count"] == 4
    assert after["root_bones"] == ["rig_root"]
    assert after["healthy"] is True, after["issues"]
    assert any("'rig_root'" in w for w in after["warnings"])


def test_add_root_never_and_rename_keep_preserves_original_names(ctx, sample_glb):
    (ctx.settings.workspace / "sample.glb").write_bytes(sample_glb)
    result = _postprocess(
        ctx,
        "sample.glb",
        "kept",
        {"add_root": "never", "rename": "keep", "root_name": "root"},
    )
    report = result["report"]
    assert report["ok"] is True
    assert report["bones_added"] == []
    assert report["renames"] == {}
    assert report["bones_renamed"] == 0
    assert report["root_bones_after"] == ["Armature"]
    after = inspect_glb(Path(result["output_path"]))
    assert after["bone_count"] == 3
    assert after["root_bones"] == ["Armature"]
    assert {"Armature", "Upper Arm", "Hand.L"} <= set(after["bone_names"])
    assert any("空格" in w for w in after["warnings"])
    assert after["healthy"] is True


def test_max_influences_and_weight_threshold_are_applied(ctx, sample_glb):
    (ctx.settings.workspace / "sample.glb").write_bytes(sample_glb)
    result = _postprocess(ctx, "sample.glb", "tight", {"max_influences": 1, "weight_threshold": 0.5})
    report = result["report"]
    assert report["options"]["max_influences"] == 1
    assert report["options"]["weight_threshold"] == 0.5
    assert report["weights"]["max_influences_after"] == 1
    assert report["weights"]["influences_removed"] >= 1
    assert report["weights"]["unweighted"] == 0

    persisted = json.loads(Path(result["report_path"]).read_text(encoding="utf-8"))
    assert persisted["tool"] == "postprocess_rig"
    assert persisted["input"] == "sample.glb"
    assert persisted["output"] == "tight.glb"
    assert persisted["options"] == report["options"]
    assert persisted["weights"] == report["weights"]

    after = inspect_glb(Path(result["output_path"]))
    assert after["max_influences"] == 1
    assert after["healthy"] is True, after["issues"]


def test_unrigged_glb_warns_but_exports(ctx, blender, tmp_path):
    script = tmp_path / "gen_unrigged.py"
    script.write_text(UNRIGGED_SCRIPT, encoding="utf-8")
    sample = ctx.settings.workspace / "unrigged.glb"
    _run_gen(blender, script, sample)
    result = _postprocess(ctx, "unrigged.glb", None, None)
    report = result["report"]
    assert report["ok"] is True
    assert report["armature_count"] == 0
    assert report["bone_count"] == 0
    assert report["root_bones_after"] == []
    assert any("没有找到 armature" in w for w in report["warnings"])
    out = ctx.settings.out_dir / "unrigged_godot.glb"
    assert out.is_file() and out.stat().st_size > 0
    after = inspect_glb(out)
    assert after["bone_count"] == 0 and after["healthy"] is False
    assert any("skin" in issue for issue in after["issues"])


def test_invalid_glb_content_fails_cleanly(ctx, blender):
    # Garbage with a .glb suffix passes the whitelist but must fail as PROCESS_FAILED with diagnostics.
    # Depends on the `blender` fixture so it is skipped (not failed) on machines without Blender.
    from unirigflow.errors import ToolError

    ws = ctx.settings.workspace
    (ws / "broken.glb").write_bytes(b"this is definitely not a glb file")
    params = postprocess_tool.make_params("broken.glb", None, None)
    with pytest.raises(ToolError) as exc:
        postprocess_tool.run_postprocess(ctx, params)
    assert exc.value.code == "PROCESS_FAILED"
    assert exc.value.log_tail  # diagnostics are attached
    # No partial outputs are left behind in out/.
    assert list(ctx.settings.out_dir.glob("*broken*")) == []
