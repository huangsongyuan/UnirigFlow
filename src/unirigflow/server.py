"""stdio MCP server exposing the UniRigFlow tools.

Run:  unirigflow-mcp   (or)   python -m unirigflow.server
Transport is always stdio: the MCP client spawns this process.
"""

from __future__ import annotations

import asyncio
import contextlib
import sys
from collections.abc import Callable
from typing import Any

from fastmcp import Context, FastMCP

from .context import AppContext
from .tools import inspect as inspect_tool
from .tools import postprocess as postprocess_tool
from .tools import rig as rig_tool

INSTRUCTIONS = """UniRigFlow turns an unrigged character model into a Godot-ready rigged GLB through a local pipeline.
Typical order for a full pipeline:
1. rig_character(model_path) -> creates workspace/out/<name>_rigged.glb (needs NVIDIA CUDA; may take minutes)
2. postprocess_rig(rigged_path) -> adds a single 'root' bone, normalises bone names and weights, exports workspace/out/<name>_godot.glb
3. inspect_rig(glb_path) -> read-only health report (bone count, root bones, influences, unweighted vertices)
All paths are relative to the workspace root unless absolute, and must stay inside the workspace.
Long running calls send MCP progress notifications when the client provides a progress token.
For clients with short tool timeouts, pass job=true, then poll get_job(job_id) (progress is stored on the job record and also forwarded as MCP progress notifications while the client session stays open); cancel with cancel_job(job_id).
Errors carry a code (INPUT_INVALID, PATH_DENIED, BACKEND_MISSING, GPU_UNAVAILABLE, TIMEOUT, PROCESS_FAILED, CANCELLED, NOT_FOUND).
"""


def _mcp_progress_listener(mcp_ctx: Context | None) -> Callable[[str, float, str], None] | None:
    """Bridge worker-thread progress callbacks to MCP progress notifications."""
    if mcp_ctx is None:
        return None
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return None

    def listener(_job_id: str, fraction: float, message: str) -> None:
        async def _send() -> None:
            with contextlib.suppress(Exception):
                await mcp_ctx.report_progress(fraction * 100.0, 100.0, message or None)

        with contextlib.suppress(RuntimeError):
            loop.call_soon_threadsafe(lambda: asyncio.ensure_future(_send()))

    return listener


def _mcp_log_progress_listener(mcp_ctx: Context | None) -> Callable[[str, float, str], None] | None:
    """Bridge background job progress to session-level MCP log notifications.

    MCP progress tokens are tied to a single request, so job=true (which returns before
    the work finishes) reports progress via notifications/message instead; clients can
    receive them with a log handler while the session stays open.
    """
    if mcp_ctx is None:
        return None
    try:
        loop = asyncio.get_running_loop()
        session = mcp_ctx.session  # capture now: request context is gone once job=true returns
    except (RuntimeError, AttributeError, LookupError):
        return None

    def listener(job_id: str, fraction: float, message: str) -> None:
        text = f"[{job_id}] {int(round(fraction * 100))}% {message}".strip()

        async def _send() -> None:
            with contextlib.suppress(Exception):
                await session.send_log_message(level="info", data=text, logger="unirigflow")

        with contextlib.suppress(RuntimeError):
            loop.call_soon_threadsafe(lambda: asyncio.ensure_future(_send()))

    return listener


def create_server(ctx: AppContext | None = None) -> FastMCP:
    ctx = ctx or AppContext.from_env()
    mcp = FastMCP(name="UniRigFlow", instructions=INSTRUCTIONS)

    @mcp.tool(
        name="rig_character",
        description=(
            "Run UniRig auto-rigging on a model inside the workspace and return the path of a rigged GLB. "
            "Accepts .glb/.gltf/.obj/.fbx. With job=true returns a job_id immediately (recommended for clients "
            "with short timeouts); poll get_job(job_id)."
        ),
    )
    async def rig_character(
        model_path: str,
        output_name: str | None = None,
        seed: int = 0,
        job: bool = False,
        *,
        mcp_ctx: Context,
    ) -> dict[str, Any]:
        params = rig_tool.make_params(model_path, output_name, seed)
        rig_tool.validate_rig(ctx, params)  # fail fast before queueing
        job_params = params.model_dump()
        runner = lambda handle: rig_tool.run_rig(  # noqa: E731
            ctx, params, cancel_event=handle.cancel_event, progress=handle.report_progress
        )
        if job:
            return ctx.jobs.submit(
                "rig_character", job_params, runner, on_progress=_mcp_log_progress_listener(mcp_ctx)
            )
        return await asyncio.to_thread(
            ctx.jobs.run_now,
            "rig_character",
            job_params,
            runner,
            on_progress=_mcp_progress_listener(mcp_ctx),
        )

    @mcp.tool(
        name="postprocess_rig",
        description=(
            "Post-process a rigged GLB with Blender headless: ensure a single root bone, normalise bone names, "
            "clean weights (max 4 influences, drop tiny weights), export a Godot-friendly GLB and a JSON report. "
            "options: {root_name='root', add_root='auto'|'always'|'never', rename='normalize'|'keep', "
            "max_influences=1..8, weight_threshold=0..0.5}."
        ),
    )
    async def postprocess_rig(
        rigged_path: str,
        output_name: str | None = None,
        options: dict[str, Any] | None = None,
        *,
        mcp_ctx: Context,
    ) -> dict[str, Any]:
        params = postprocess_tool.make_params(rigged_path, output_name, options)
        postprocess_tool.validate_postprocess(ctx, params)  # fail fast before doing any work
        runner = lambda handle: postprocess_tool.run_postprocess(  # noqa: E731
            ctx, params, cancel_event=handle.cancel_event, progress=handle.report_progress
        )
        return await asyncio.to_thread(
            ctx.jobs.run_now,
            "postprocess_rig",
            params.model_dump(),
            runner,
            on_progress=_mcp_progress_listener(mcp_ctx),
        )

    @mcp.tool(
        name="inspect_rig",
        description=(
            "Read-only inspection of a .glb inside the workspace (no Blender/GPU needed): bone count, root bones, "
            "max weight influences, unweighted vertices, joint reference errors and name warnings."
        ),
    )
    def inspect_rig(glb_path: str) -> dict[str, Any]:
        return inspect_tool.run_inspect(ctx, glb_path)

    @mcp.tool(name="get_job", description="Get status/progress/result/error of a job by job_id.")
    def get_job(job_id: str) -> dict[str, Any]:
        return ctx.jobs.get(job_id)

    @mcp.tool(name="list_jobs", description="List the most recent jobs (newest first).")
    def list_jobs(limit: int = 10) -> dict[str, Any]:
        limit = max(1, min(int(limit), 50))
        items = ctx.jobs.store.list_recent(limit)
        return {
            "ok": True,
            "jobs": [
                {"job_id": j["id"], "tool": j["tool"], "status": j["status"], "created_at": j["created_at"]} for j in items
            ],
        }

    @mcp.tool(name="cancel_job", description="Request cancellation of a queued/running job.")
    def cancel_job(job_id: str) -> dict[str, Any]:
        return ctx.jobs.cancel(job_id)

    return mcp


def main() -> None:
    try:
        ctx = AppContext.from_env()
    except (ValueError, OSError) as exc:
        print(f"unirigflow: 配置错误: {exc}", file=sys.stderr)
        raise SystemExit(2) from exc
    mcp = create_server(ctx)
    try:
        mcp.run(transport="stdio", show_banner=False)
    except TypeError:  # older fastmcp without show_banner
        mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
