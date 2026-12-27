import asyncio
import json
import re
from pathlib import Path

import pytest
from fastmcp import Client
from fastmcp.client.transports import StdioTransport

REPO = Path(__file__).resolve().parents[1]


def _claude_example():
    path = REPO / "config" / "claude_desktop_config.json.example"
    return json.loads(path.read_text(encoding="utf-8"))["mcpServers"]["unirigflow"]


def test_uvx_example_shape():
    path = REPO / "config" / "uvx_config.json.example"
    server = json.loads(path.read_text(encoding="utf-8"))["mcpServers"]["unirigflow"]
    assert server["command"] == "uvx"
    assert server["args"] == ["--from", "unirigflow", "unirigflow-mcp"]
    assert set(server["env"]) == {"UNIRIGFLOW_WORKSPACE", "UNIRIGFLOW_RIG_TIMEOUT"}
    assert server["env"]["UNIRIGFLOW_WORKSPACE"] == "<WORKSPACE>"
    assert server["env"]["UNIRIGFLOW_RIG_TIMEOUT"] == "1800"
    # The uvx/uvx config example uses the same env variable names as the repo example.
    claude = _claude_example()
    assert set(server["env"]) == set(claude["env"])


def test_plugin_manifest_is_thin_and_points_to_repo():
    manifest = json.loads((REPO / "plugin" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["name"] == "unirigflow"
    assert manifest["repository"] == "https://github.com/huangsongyuan/UnirigFlow"
    assert manifest["mcp"]["transport"] == "stdio"
    assert manifest["mcp"]["args"] == ["--from", "unirigflow", "unirigflow-mcp"]
    assert manifest["kind"] == "informational"
    # No bundled binaries/weights/scripts: only documentation links.
    assert not any(k in manifest for k in ("files", "scripts", "binaries", "weights"))


def test_claude_desktop_example_shape():
    server = _claude_example()
    assert server["args"] == ["-m", "unirigflow.server"]
    assert server["command"] == "<REPO>/.venv/bin/python"
    assert set(server["env"]) == {"UNIRIGFLOW_WORKSPACE", "UNIRIGFLOW_RIG_TIMEOUT"}
    assert server["env"]["UNIRIGFLOW_WORKSPACE"] == "<REPO>/workspace"


def test_dsh_patch_matches_claude_example():
    text = (REPO / "config" / "dsh_patch.yml").read_text(encoding="utf-8")
    server = _claude_example()
    assert "transport: stdio" in text
    assert f"command: {server['command']}" in text
    assert "-m\n" + "        - unirigflow.server" in text
    yaml_env = dict(re.findall(r"^\s+(UNIRIGFLOW_[A-Z_]+):\s*\"?([^\"\n]+)\"?\s*$", text, re.MULTILINE))
    assert yaml_env == server["env"]


def test_claude_desktop_example_launches_server_via_stdio(tmp_path):
    """Run the exact command/args from the example config as a real stdio MCP subprocess."""
    server = _claude_example()
    python = Path(server["command"].replace("<REPO>", str(REPO)))
    if not python.is_file():
        pytest.skip("repo .venv python not available")
    ws = tmp_path / "workspace"
    ws.mkdir()
    env = {k: v.replace("<REPO>", str(REPO)) for k, v in server["env"].items()}
    env["UNIRIGFLOW_WORKSPACE"] = str(ws)
    env["UNIRIGFLOW_DATA_DIR"] = str(tmp_path / "data")

    async def _run():
        transport = StdioTransport(
            command=str(python),
            args=list(server["args"]),
            env=env,
            cwd=str(REPO),
        )
        async with Client(transport) as client:
            tools = sorted(t.name for t in await client.list_tools())
            result = await client.call_tool("list_jobs", {}, raise_on_error=False)
            return tools, result

    tools, result = asyncio.run(_run())
    assert {"rig_character", "postprocess_rig", "inspect_rig", "get_job", "list_jobs", "cancel_job"} <= set(tools)
    assert result.is_error is False
    assert result.data == {"ok": True, "jobs": []}
