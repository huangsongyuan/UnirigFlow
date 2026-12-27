import asyncio
import json

from fastmcp import Client

from unirigflow.server import create_server


def _extract(result):
    if isinstance(result, Exception):
        return None, str(result), True
    data = getattr(result, "data", None)
    content = getattr(result, "content", None) or []
    text = "\n".join(getattr(c, "text", "") for c in content if hasattr(c, "text"))
    is_error = bool(getattr(result, "is_error", False))
    if not isinstance(data, dict) and text:
        try:
            data = json.loads(text)
        except (ValueError, TypeError):
            data = None
    return data, text, is_error


def call(server, tool, arguments=None):
    async def _run():
        async with Client(server) as client:
            try:
                return await client.call_tool(tool, arguments or {}, raise_on_error=False)
            except TypeError:
                try:
                    return await client.call_tool(tool, arguments or {})
                except Exception as exc:  # noqa: BLE001
                    return exc

    return _extract(asyncio.run(_run()))


def list_tool_names(server):
    async def _run():
        async with Client(server) as client:
            return [t.name for t in await client.list_tools()]

    return asyncio.run(_run())


def test_server_registers_expected_tools(ctx):
    server = create_server(ctx)
    names = set(list_tool_names(server))
    assert {"rig_character", "postprocess_rig", "inspect_rig", "get_job", "list_jobs", "cancel_job"} <= names


def test_inspect_tool_round_trip(ctx):
    from glb_helpers import write_rigged_glb

    write_rigged_glb(
        ctx.settings.workspace / "hero.glb",
        weights_rows=[(1, 0, 0, 0), (0.5, 0.5, 0, 0)],
        parents={1: 0},
    )
    data, text, is_error = call(create_server(ctx), "inspect_rig", {"glb_path": "hero.glb"})
    assert not is_error, text
    assert data is not None and data["ok"] is True
    assert data["bone_count"] == 2 and data["root_bones"] == ["root"] and data["healthy"] is True


def test_inspect_rejects_paths_outside_workspace(ctx):
    _, text, is_error = call(create_server(ctx), "inspect_rig", {"glb_path": "../secret.glb"})
    assert is_error
    assert "PATH_DENIED" in text or "workspace" in text


def test_rig_character_reports_missing_backend(ctx, monkeypatch):
    from unirigflow.backends import unirig

    monkeypatch.setattr(unirig, "gpu_status", lambda: {"available": True, "detail": "fake GPU", "reason": None})
    (ctx.settings.workspace / "hero.glb").write_bytes(b"glTF")
    _, text, is_error = call(create_server(ctx), "rig_character", {"model_path": "hero.glb"})
    assert is_error
    assert "BACKEND_MISSING" in text


def test_rig_character_reports_unavailable_gpu(ctx, monkeypatch):
    from unirigflow.backends import unirig

    monkeypatch.setattr(
        unirig, "gpu_status", lambda: {"available": False, "detail": None, "reason": "测试用：无 GPU"}
    )
    (ctx.settings.workspace / "hero.glb").write_bytes(b"glTF")
    _, text, is_error = call(create_server(ctx), "rig_character", {"model_path": "hero.glb"})
    assert is_error
    assert "GPU_UNAVAILABLE" in text
    assert "测试用：无 GPU" in text


def test_rig_character_validates_input_before_backend(ctx):
    _, text, is_error = call(create_server(ctx), "rig_character", {"model_path": "../nope.glb"})
    assert is_error
    assert "PATH_DENIED" in text


def test_rig_character_sends_mcp_progress(ctx, monkeypatch):
    from pathlib import Path

    from unirigflow.backends import unirig

    monkeypatch.setattr(unirig, "ensure_ready", lambda _settings: None)

    def fake_run(settings, *, input_model, output_tmp, seed=0, cancel_event=None, progress=None):
        assert progress is not None
        progress(0.25, "stage 1")
        progress(0.75, "stage 2")
        Path(output_tmp).write_bytes(b"rigged")
        return {"duration_s": 0.1, "warnings": [], "log_path": "x", "log_tail": ""}

    monkeypatch.setattr(unirig, "run_rig", fake_run)
    (ctx.settings.workspace / "hero.glb").write_bytes(b"glTF")
    events = []

    async def progress_handler(progress, total, message):
        events.append((progress, total, message))

    async def _run():
        async with Client(create_server(ctx)) as client:
            return await client.call_tool(
                "rig_character",
                {"model_path": "hero.glb"},
                progress_handler=progress_handler,
                raise_on_error=False,
            )

    result = asyncio.run(_run())
    data, text, is_error = _extract(result)
    assert not is_error, text
    assert data is not None and data["ok"] is True
    values = [e[0] for e in events]
    assert values and values == sorted(values)
    assert values[0] == 0.0 and values[-1] == 100.0
    assert any("stage 1" in (e[2] or "") for e in events)


def test_rig_character_job_mode_sends_log_progress(ctx, monkeypatch):
    import time
    from pathlib import Path

    from unirigflow.backends import unirig

    monkeypatch.setattr(unirig, "ensure_ready", lambda _settings: None)

    def fake_run(settings, *, input_model, output_tmp, seed=0, cancel_event=None, progress=None):
        assert progress is not None
        progress(0.5, "job stage")
        time.sleep(0.05)
        Path(output_tmp).write_bytes(b"rigged")
        return {"duration_s": 0.1, "warnings": [], "log_path": "x", "log_tail": ""}

    monkeypatch.setattr(unirig, "run_rig", fake_run)
    (ctx.settings.workspace / "hero.glb").write_bytes(b"glTF")
    events = []

    async def log_handler(params):
        events.append((params.level, params.logger, params.data))

    async def _run():
        async with Client(create_server(ctx), log_handler=log_handler) as client:
            first = await client.call_tool(
                "rig_character",
                {"model_path": "hero.glb", "job": True},
                raise_on_error=False,
            )
            data, text, is_error = _extract(first)
            assert not is_error, text
            job_id = data["job_id"]
            deadline = asyncio.get_running_loop().time() + 5
            job = None
            while asyncio.get_running_loop().time() < deadline:
                got = await client.call_tool("get_job", {"job_id": job_id}, raise_on_error=False)
                job, _, _ = _extract(got)
                if job["status"] in ("succeeded", "failed", "cancelled"):
                    await asyncio.sleep(0.05)
                    break
                await asyncio.sleep(0.02)
            assert job is not None and job["status"] == "succeeded", job

    asyncio.run(_run())
    texts = [data for _, _, data in events]
    assert any("50%" in t and "job stage" in t for t in texts), events


def test_postprocess_reports_missing_blender(ctx, tmp_path):
    from conftest import make_settings
    from unirigflow.context import AppContext
    from unirigflow.jobs import JobManager

    settings = make_settings(ctx.settings.workspace.parent, blender=str(tmp_path / "no-blender-here"))
    server_ctx = AppContext(settings=settings, jobs=JobManager(settings.jobs_dir))
    try:
        (settings.workspace / "rigged.glb").write_bytes(b"glTF")
        _, text, is_error = call(create_server(server_ctx), "postprocess_rig", {"rigged_path": "rigged.glb"})
        assert is_error
        assert "BACKEND_MISSING" in text
    finally:
        server_ctx.jobs.shutdown()


def test_postprocess_rejects_bad_options(ctx):
    (ctx.settings.workspace / "rigged.glb").write_bytes(b"glTF")
    _, text, is_error = call(
        create_server(ctx), "postprocess_rig", {"rigged_path": "rigged.glb", "options": {"max_influences": 99}}
    )
    assert is_error
    assert "INPUT_INVALID" in text


def test_job_tools_round_trip(ctx):
    server = create_server(ctx)
    data, text, is_error = call(server, "get_job", {"job_id": "deadbeefcafe"})
    assert is_error and "NOT_FOUND" in text
    data, text, is_error = call(server, "list_jobs", {})
    assert not is_error and data is not None and data["jobs"] == []
