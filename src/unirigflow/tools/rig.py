"""rig_character: UniRig auto-rigging (M0 validates input and reports the missing backend)."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ..backends import unirig
from ..context import AppContext
from ..errors import ToolError
from ..safety import ALLOWED_INPUT_SUFFIXES, resolve_in_workspace


class RigParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model_path: str
    output_name: str | None = None
    seed: int = Field(default=0, ge=0, le=2**31 - 1)


def validate_rig(ctx: AppContext, params: RigParams) -> Path:
    """Path whitelist + backend readiness; raises before any job is queued."""
    settings = ctx.settings
    src = resolve_in_workspace(
        params.model_path,
        settings.workspace,
        suffixes=ALLOWED_INPUT_SUFFIXES,
        max_bytes=settings.max_input_bytes,
        label="model_path",
    )
    unirig.ensure_ready(settings)
    return src


def run_rig(ctx: AppContext, params: RigParams, *, cancel_event: threading.Event | None = None) -> dict[str, Any]:
    src = validate_rig(ctx, params)
    # M1: invoke the UniRig backend in its own venv and return the rigged GLB path.
    raise ToolError("BACKEND_MISSING", f"UniRig 推理后端尚未接入（输入已校验: {src.name}）")


def make_params(model_path: str, output_name: str | None, seed: int) -> RigParams:
    try:
        return RigParams.model_validate({"model_path": model_path, "output_name": output_name, "seed": seed})
    except ValidationError as exc:
        raise ToolError("INPUT_INVALID", f"参数无效: {exc.errors()[0].get('msg', str(exc))}", extra={"errors": exc.errors()[:5]}) from exc
