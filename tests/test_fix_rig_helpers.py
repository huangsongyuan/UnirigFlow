import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "src" / "unirigflow" / "blender_scripts" / "fix_rig.py"


def load_helpers():
    spec = importlib.util.spec_from_file_location("fix_rig_helpers", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_sanitize_and_unique_names():
    mod = load_helpers()
    assert mod.sanitize_name("Upper Arm") == "Upper_Arm"
    assert mod.sanitize_name("  ... ") == "bone"
    assert mod.sanitize_name("mixamorig:Hips") == "mixamorig_Hips"
    assert mod.sanitize_name("Hand.L") == "Hand.L"

    mapping = mod.unique_names(["root", "Upper Arm", "Upper_Arm", "a  b", "a_b"])
    assert mapping["Upper Arm"] == "Upper_Arm_2"
    assert "Upper_Arm" not in mapping  # already clean, keeps its name
    assert mapping["a  b"] == "a_b_2"
    assert "root" not in mapping and "Hand.L" not in mapping


def test_unique_names_collapses_to_reserved():
    mod = load_helpers()
    mapping = mod.unique_names(["bad name", "bad_name"], reserved={"root"})
    assert mapping["bad name"] == "bad_name_2"


def test_script_parses_without_blender():
    import ast

    ast.parse(SCRIPT.read_text(encoding="utf-8"))
