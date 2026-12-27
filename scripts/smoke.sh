#!/usr/bin/env bash
# End-to-end smoke test (M1):
#   doctor -> backend readiness -> sample GLB -> rig_character -> postprocess_rig -> inspect_rig
# Needs Linux/WSL2 + NVIDIA GPU, the installed UniRig backend + weights, and Blender 4.2+.
# Set SMOKE_ALLOW_SKIP=1 to exit 0 (after doctor) when a backend is not ready.
set -euo pipefail
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"
PY="${PYTHON:-$REPO_ROOT/.venv/bin/python}"
[ -x "$PY" ] || { echo "未找到 $PY，请先运行 ./install.sh" >&2; exit 1; }
ALLOW_SKIP="${SMOKE_ALLOW_SKIP:-0}"

echo "== doctor =="
"$PY" -m unirigflow.doctor

echo "== 后端就绪检查 =="
if ! PREFLIGHT="$("$PY" - "$ALLOW_SKIP" <<'PY'
import sys

from unirigflow.backends import blender as blender_backend
from unirigflow.backends import unirig
from unirigflow.config import settings_from_env
from unirigflow.errors import ToolError

allow_skip = sys.argv[1] == "1"
settings = settings_from_env()
for name, check in (("unirig", unirig.ensure_ready), ("blender", blender_backend.ensure_ready)):
    try:
        check(settings)
    except ToolError as exc:
        print(f"[smoke] {name} 未就绪: {exc.to_dict()}", file=sys.stderr)
        if allow_skip:
            print("skip")
            raise SystemExit(0)
        print(
            "提示: 安装缺失组件（./install.sh --with-weights；Blender 4.2+ / UNIRIGFLOW_BLENDER），"
            "或设置 SMOKE_ALLOW_SKIP=1 仅运行 doctor。",
            file=sys.stderr,
        )
        raise SystemExit(1)
print("ready")
PY
)"; then
  exit 1
fi
if [ "$PREFLIGHT" = "skip" ]; then
  echo "== smoke 已跳过端到端绑定（后端未就绪，SMOKE_ALLOW_SKIP=1）=="
  exit 0
fi

echo "== 准备示例模型 =="
SAMPLE_PATH="$("$PY" -c 'from unirigflow.config import settings_from_env; print(settings_from_env().workspace / "smoke_sample.glb")')"
if [ ! -f "$SAMPLE_PATH" ]; then
  "$PY" scripts/make_sample.py "$SAMPLE_PATH"
else
  echo "复用示例模型: $SAMPLE_PATH"
fi

echo "== 端到端: rig_character -> postprocess_rig -> inspect_rig =="
"$PY" - "$SAMPLE_PATH" <<'PY'
import sys
from pathlib import Path

from unirigflow.config import ensure_dirs, settings_from_env
from unirigflow.context import AppContext
from unirigflow.jobs import JobManager
from unirigflow.tools import inspect as inspect_tool
from unirigflow.tools import postprocess as postprocess_tool
from unirigflow.tools import rig as rig_tool

settings = settings_from_env()
ensure_dirs(settings)
sample = Path(sys.argv[1]).resolve()
ctx = AppContext(settings=settings, jobs=JobManager(settings.jobs_dir))
try:
    print("[smoke] rig_character ...", flush=True)
    rigged = rig_tool.run_rig(ctx, rig_tool.make_params(sample.name, "smoke_rigged", 0))
    print(
        f"[smoke] rigged -> {rigged['output_path']} ({rigged['duration_s']}s) log={rigged['log_path']}",
        flush=True,
    )

    print("[smoke] postprocess_rig ...", flush=True)
    post = postprocess_tool.run_postprocess(
        ctx, postprocess_tool.make_params(rigged["output_path"], "smoke_godot", None)
    )
    print(f"[smoke] postprocessed -> {post['output_path']} report={post['report_path']}", flush=True)

    report = inspect_tool.run_inspect(ctx, post["output_path"])
    print(
        "[smoke] inspect: "
        f"bones={report['bone_count']} roots={report['root_bones']} "
        f"unweighted={report['unweighted_vertices']} healthy={report['healthy']}",
        flush=True,
    )
    assert report["ok"] is True, report
    assert report["bone_count"] >= 1, report
    assert report["root_bones"] == ["root"], report
    assert report["healthy"] is True, report.get("issues")
    print("[smoke] PASS")
finally:
    ctx.jobs.shutdown()
PY

echo "== M1 冒烟通过 =="
