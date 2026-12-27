import pytest

from glb_helpers import make_glb, write_rigged_glb
from unirigflow.errors import ToolError
from unirigflow.glb import inspect_glb
from unirigflow.tools import inspect as inspect_tool


def test_healthy_rig_reports_clean(tmp_path):
    path = write_rigged_glb(
        tmp_path / "hero.glb",
        weights_rows=[(1, 0, 0, 0), (0.6, 0.4, 0, 0), (0.25, 0.75, 0, 0)],
        parents={1: 0},
    )
    report = inspect_glb(path)
    assert report["healthy"] is True
    assert report["bone_count"] == 2
    assert report["root_bones"] == ["root"]
    assert report["max_influences"] == 2
    assert report["unweighted_vertices"] == 0
    assert report["issues"] == []
    assert report["warnings"] == []


def test_unweighted_vertices_and_many_influences_are_issues(tmp_path):
    path = write_rigged_glb(
        tmp_path / "broken.glb",
        weights_rows=[(0, 0, 0, 0), (0.4, 0.3, 0.2, 0.1), (0, 0, 0, 0)],
        bone_names=("root", "a", "b", "c", "d"),
        parents={1: 0, 2: 0, 3: 0},
    )
    report = inspect_glb(path)
    assert report["healthy"] is False
    assert report["unweighted_vertices"] == 2
    assert report["max_influences"] == 4
    assert any("没有任何权重" in issue for issue in report["issues"])


def test_multiple_roots_and_bad_names(tmp_path):
    path = write_rigged_glb(
        tmp_path / "roots.glb",
        weights_rows=[(1, 0, 0, 0)],
        bone_names=("root", "Armature", "Upper Arm"),
        parents={2: 1},
    )
    report = inspect_glb(path)
    assert report["root_bones"] == ["root", "Armature"]
    assert any("根骨骼" in issue for issue in report["issues"])
    assert report["healthy"] is False
    assert any("空格" in warning for warning in report["warnings"])


def test_single_non_root_name_is_warning_only(tmp_path):
    path = write_rigged_glb(tmp_path / "rig.glb", weights_rows=[(1, 0, 0, 0)], bone_names=("Armature",), parents={})
    report = inspect_glb(path)
    assert report["healthy"] is True
    assert report["root_bones"] == ["Armature"]
    assert any("'Armature'" in warning for warning in report["warnings"])


def test_out_of_skin_joint_reference_is_reported(tmp_path):
    path = write_rigged_glb(
        tmp_path / "refs.glb",
        weights_rows=[(0.5, 0.5, 0, 0)],
        joints_rows=[(0, 7, 0, 0)],
        bone_names=("root", "spine"),
        parents={1: 0},
    )
    report = inspect_glb(path)
    assert any("不存在的骨骼索引" in issue for issue in report["issues"])


def test_invalid_files_raise_input_invalid(tmp_path):
    path = tmp_path / "junk.glb"
    path.write_bytes(b"not a glb file at all")
    with pytest.raises(ToolError) as exc:
        inspect_glb(path)
    assert exc.value.code == "INPUT_INVALID"

    bad_json = tmp_path / "bad-json.glb"
    bad_json.write_bytes(make_glb({"asset": {"version": "2.0"}}).replace(b'"2.0"', b'"2.0'))
    with pytest.raises(ToolError) as exc:
        inspect_glb(bad_json)
    assert exc.value.code == "INPUT_INVALID"

    empty = tmp_path / "empty-scene.glb"
    empty.write_bytes(make_glb({"asset": {"version": "2.0"}}))
    report = inspect_glb(empty)
    assert report["bone_count"] == 0 and report["healthy"] is False


def test_run_inspect_enforces_workspace_and_suffix(ctx):
    ws = ctx.settings.workspace
    ok = write_rigged_glb(ws / "ok.glb", weights_rows=[(1, 0, 0, 0)], bone_names=("root",), parents={})
    result = inspect_tool.run_inspect(ctx, "ok.glb")
    assert result["ok"] is True and PathAwareName(result["path"]) == ok.name

    (ws / "model.gltf").write_text("{}")
    with pytest.raises(ToolError) as exc:
        inspect_tool.run_inspect(ctx, "model.gltf")
    assert exc.value.code == "INPUT_INVALID"

    with pytest.raises(ToolError) as exc:
        inspect_tool.run_inspect(ctx, "../outside.glb")
    assert exc.value.code == "PATH_DENIED"


def test_non_glb_inputs_get_actionable_hints(ctx):
    ws = ctx.settings.workspace
    for name, keyword in (("model.gltf", "glTF Binary"), ("character.fbx", "rig_character"), ("mesh.obj", "postprocess_rig")):
        (ws / name).write_text("placeholder", encoding="utf-8")
        with pytest.raises(ToolError) as exc:
            inspect_tool.run_inspect(ctx, name)
        assert exc.value.code == "INPUT_INVALID"
        assert exc.value.hint and keyword in exc.value.hint
        assert ".glb" in exc.value.hint

    (ws / "notes.txt").write_text("x", encoding="utf-8")
    with pytest.raises(ToolError) as exc:
        inspect_tool.run_inspect(ctx, "notes.txt")
    assert exc.value.code == "INPUT_INVALID"


def test_gltf_json_and_fbx_content_renamed_as_glb_get_specific_errors(tmp_path):
    gltf = tmp_path / "text.glb"
    gltf.write_text('{"asset": {"version": "2.0"}}', encoding="utf-8")
    with pytest.raises(ToolError) as exc:
        inspect_glb(gltf)
    assert exc.value.code == "INPUT_INVALID"
    assert "文本 glTF" in exc.value.message
    assert exc.value.hint and ".glb" in exc.value.hint

    fbx = tmp_path / "binary.glb"
    fbx.write_bytes(b"Kaydara FBX Binary  \x00\x1a\x00" + b"\x00" * 32)
    with pytest.raises(ToolError) as exc:
        inspect_glb(fbx)
    assert exc.value.code == "INPUT_INVALID"
    assert "FBX" in exc.value.message
    assert exc.value.hint and "rig_character" in exc.value.hint


def test_compressed_glb_warns_and_skips_weight_stats(tmp_path):
    from glb_helpers import make_glb, rigged_gltf

    gltf, binary = rigged_gltf(weights_rows=[(1, 0, 0, 0)], parents={1: 0})
    gltf["extensionsUsed"] = ["KHR_draco_mesh_compression", "KHR_texture_basisu"]
    gltf["extensionsRequired"] = ["KHR_draco_mesh_compression"]
    path = tmp_path / "draco.glb"
    path.write_bytes(make_glb(gltf, binary))
    report = inspect_glb(path)
    assert report["compressed"] is True
    assert "KHR_draco_mesh_compression" in report["extensions_used"]
    assert "KHR_texture_basisu" in report["extensions_used"]
    assert any("KHR_draco_mesh_compression" in w and "跳过权重统计" in w for w in report["warnings"])
    assert not any("没有任何权重" in issue for issue in report["issues"])
    assert report["vertex_count"] == 0 and report["unweighted_vertices"] == 0
    assert report["bone_count"] == 2 and report["root_bones"] == ["root"]


def test_uncompressed_glb_reports_empty_extensions(tmp_path):
    path = write_rigged_glb(tmp_path / "plain.glb", weights_rows=[(1, 0, 0, 0)])
    report = inspect_glb(path)
    assert report["compressed"] is False
    assert report["extensions_used"] == []


def PathAwareName(path: str) -> str:
    from pathlib import Path

    return Path(path).name
