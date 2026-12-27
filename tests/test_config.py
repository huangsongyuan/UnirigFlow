import pytest

from unirigflow.config import settings_from_env


def test_defaults_point_at_repo_workspace(monkeypatch, tmp_path):
    for key in ("UNIRIGFLOW_WORKSPACE", "UNIRIGFLOW_DATA_DIR", "UNIRIGFLOW_BLENDER", "UNIRIGFLOW_UNIRIG_PYTHON", "UNIRIGFLOW_RIG_TIMEOUT", "UNIRIGFLOW_POST_TIMEOUT", "UNIRIGFLOW_MAX_INPUT_MB"):
        monkeypatch.delenv(key, raising=False)
    settings = settings_from_env()
    repo_root = tmp_path.parents[0]
    assert settings.workspace.name == "workspace"
    assert settings.rig_timeout == 1800.0
    assert settings.post_timeout == 600.0
    assert settings.max_input_bytes == 200 * 1024 * 1024
    assert settings.blender is None
    assert settings.out_dir == settings.workspace / "out"
    assert settings.jobs_dir == settings.data_dir / "jobs"
    assert settings.hf_home == settings.data_dir / "models" / "hf"
    assert settings.hf_home == settings.models_dir / "hf"
    _ = repo_root  # only kept to document that tmp paths are not used here


def test_env_overrides(monkeypatch, tmp_path):
    ws = tmp_path / "ws"
    data = tmp_path / "data"
    monkeypatch.setenv("UNIRIGFLOW_WORKSPACE", str(ws))
    monkeypatch.setenv("UNIRIGFLOW_DATA_DIR", str(data))
    monkeypatch.setenv("UNIRIGFLOW_BLENDER", "/opt/blender")
    monkeypatch.setenv("UNIRIGFLOW_UNIRIG_PYTHON", str(tmp_path / "py"))
    monkeypatch.setenv("UNIRIGFLOW_RIG_TIMEOUT", "42")
    monkeypatch.setenv("UNIRIGFLOW_POST_TIMEOUT", "7.5")
    monkeypatch.setenv("UNIRIGFLOW_MAX_INPUT_MB", "5")
    settings = settings_from_env()
    assert settings.workspace == ws.resolve()
    assert settings.data_dir == data.resolve()
    assert settings.blender == "/opt/blender"
    assert settings.unirig_python == (tmp_path / "py").resolve()
    assert settings.rig_timeout == 42.0
    assert settings.post_timeout == 7.5
    assert settings.max_input_bytes == 5 * 1024 * 1024


@pytest.mark.parametrize("name,value", [("UNIRIGFLOW_RIG_TIMEOUT", "abc"), ("UNIRIGFLOW_POST_TIMEOUT", "-1"), ("UNIRIGFLOW_MAX_INPUT_MB", "0")])
def test_invalid_numbers_raise(monkeypatch, name, value):
    monkeypatch.setenv(name, value)
    with pytest.raises(ValueError):
        settings_from_env()
