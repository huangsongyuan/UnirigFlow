from unirigflow.backends import blender as blender_backend
from unirigflow.backends import unirig
from unirigflow.config import ensure_dirs
from unirigflow.doctor import collect, render_text
from unirigflow.errors import ToolError


def test_doctor_reports_retention_and_modes(settings, monkeypatch):
    monkeypatch.setattr(blender_backend, "ensure_ready", lambda _s: (_ for _ in ()).throw(ToolError("BACKEND_MISSING", "no blender")))
    monkeypatch.setattr(unirig, "gpu_status", lambda: {"available": False, "detail": None, "reason": "测试无 GPU"})
    monkeypatch.setattr(unirig, "missing_weights", lambda _s: [])
    ensure_dirs(settings)
    (settings.logs_dir / "rig-a.log").write_text("hello", encoding="utf-8")
    (settings.jobs_dir / "abcdef012345.json").write_text("{}", encoding="utf-8")

    info = collect(settings)
    logs = info["retention"]["logs"]
    jobs = info["retention"]["jobs"]
    assert logs["files"] == 1 and logs["bytes"] == 5
    assert logs["max_files"] == settings.log_max_files == 50
    assert logs["max_age_days"] == settings.log_max_age_days == 14.0
    assert jobs["files"] == 1
    assert jobs["max_files"] == settings.job_max_files == 200
    assert info["modes"]["inspect_rig"] is True
    assert info["modes"]["postprocess_rig"] is False
    assert info["modes"]["rig_character"] is False
    assert any("测试无 GPU" in w for w in info["warnings"])

    text = render_text(info)
    assert "logs      : 1 files (0.0 KB)" in text
    assert "jobs      : 1 records" in text
    assert "keep 50 / 14d" in text
