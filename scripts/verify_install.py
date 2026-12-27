#!/usr/bin/env python3
"""Smoke-test an installed wheel: doctor CLI + stdio MCP server.

Run with the Python from the target virtualenv after installing the wheel:
    /tmp/venv/bin/python scripts/verify_install.py
It does not touch the repository checkout, GPU or Blender.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def _entry_point(name: str) -> str:
    script_dir = Path(sys.executable).parent
    candidates = [script_dir / name, script_dir / f"{name}.exe", script_dir / f"{name}.cmd"]
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    found = shutil.which(name)
    if found:
        return found
    raise SystemExit(f"entry point not found: {name}")


def main() -> int:
    mcp = _entry_point("unirigflow-mcp")
    doctor = _entry_point("unirigflow-doctor")

    with tempfile.TemporaryDirectory(prefix="unirigflow-verify-") as tmp:
        root = Path(tmp)
        workspace = root / "workspace"
        data_dir = root / "data"
        workspace.mkdir()
        env = os.environ.copy()
        env["UNIRIGFLOW_WORKSPACE"] = str(workspace)
        env["UNIRIGFLOW_DATA_DIR"] = str(data_dir)

        proc = subprocess.run(
            [doctor, "--json"],
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        if proc.returncode != 0:
            print(proc.stdout, file=sys.stderr)
            print(proc.stderr, file=sys.stderr)
            raise SystemExit(f"doctor failed with exit code {proc.returncode}")
        info = json.loads(proc.stdout)
        version = info["version"]

        from fastmcp import Client
        from fastmcp.client.transports import StdioTransport

        expected_tools = {
            "rig_character",
            "postprocess_rig",
            "inspect_rig",
            "get_job",
            "list_jobs",
            "cancel_job",
        }

        async def _run() -> tuple[list[str], object]:
            transport = StdioTransport(
                command=mcp,
                args=[],
                env=env,
                cwd=str(workspace),
            )
            async with Client(transport) as client:
                tools = sorted(t.name for t in await client.list_tools())
                result = await client.call_tool("list_jobs", {}, raise_on_error=False)
                return tools, result

        tools, result = asyncio.run(_run())
        if not expected_tools.issubset(set(tools)):
            raise SystemExit(f"missing tools: {sorted(expected_tools - set(tools))}")
        if result.is_error or result.data != {"ok": True, "jobs": []}:
            raise SystemExit(f"unexpected list_jobs response: {result!r}")

    print(f"OK: unirigflow {version} installed; entry points work; tools={','.join(tools)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
