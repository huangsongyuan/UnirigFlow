"""CUDA version -> torch / torchvision / spconv / PyG dependency matrix.

`install.sh` calls ``python -m unirigflow.cuda_matrix --shell <cuda>`` to get the
pinned package specs for the driver CUDA version, so the selection logic can be
unit-tested without an NVIDIA GPU or network access.
"""

from __future__ import annotations

import argparse
import json
import re
import shlex
from dataclasses import asdict, dataclass

MIN_CUDA = (11, 8)


@dataclass(frozen=True)
class CudaMatrix:
    """Pinned dependency set for one CUDA build tag (for example cu126)."""

    tag: str
    torch: str
    torchvision: str
    spconv: str
    scatter: str
    cluster: str
    pyg_index: str

    def shell_vars(self) -> dict[str, str]:
        """Variable names consumed by install.sh (eval-able)."""
        return {
            "TAG": self.tag,
            "TORCH_SPEC": self.torch,
            "TORCHVISION_SPEC": self.torchvision,
            "SPCONV_SPEC": self.spconv,
            "SCATTER_VERSION": self.scatter,
            "CLUSTER_VERSION": self.cluster,
            "PYG_INDEX": self.pyg_index,
        }


_MATRICES: tuple[CudaMatrix, ...] = (
    CudaMatrix(
        tag="cu126",
        torch="torch==2.7.1+cu126",
        torchvision="torchvision==0.22.1+cu126",
        spconv="spconv-cu126==2.3.8",
        scatter="2.1.2+pt27cu126",
        cluster="1.6.3+pt27cu126",
        pyg_index="https://data.pyg.org/whl/torch-2.7.0+cu126.html",
    ),
    CudaMatrix(
        tag="cu124",
        torch="torch==2.6.0+cu124",
        torchvision="torchvision==0.21.0+cu124",
        spconv="spconv-cu124==2.3.8",
        scatter="2.1.2+pt26cu124",
        cluster="1.6.3+pt26cu124",
        pyg_index="https://data.pyg.org/whl/torch-2.6.0+cu124.html",
    ),
    CudaMatrix(
        tag="cu121",
        torch="torch==2.5.1+cu121",
        torchvision="torchvision==0.20.1+cu121",
        spconv="spconv-cu121==2.3.8",
        scatter="2.1.2+pt25cu121",
        cluster="1.6.3+pt25cu121",
        pyg_index="https://data.pyg.org/whl/torch-2.5.0+cu121.html",
    ),
    CudaMatrix(
        tag="cu118",
        torch="torch==2.5.1+cu118",
        torchvision="torchvision==0.20.1+cu118",
        spconv="spconv-cu118==2.3.8",
        scatter="2.1.2+pt25cu118",
        cluster="1.6.3+pt25cu118",
        pyg_index="https://data.pyg.org/whl/torch-2.5.0+cu118.html",
    ),
)

MATRICES: dict[str, CudaMatrix] = {matrix.tag: matrix for matrix in _MATRICES}


def parse_cuda_version(text: str | None) -> tuple[int, int] | None:
    """Return (major, minor) from text such as \"12.6\" or a full nvidia-smi line."""
    if not text:
        return None
    raw = str(text)
    # Prefer the explicit "CUDA Version: x.y" field in nvidia-smi banners over driver numbers.
    match = re.search(r"CUDA Version:\s*(\d+)\.(\d+)", raw) or re.search(r"(\d+)\.(\d+)", raw)
    if not match:
        return None
    return int(match.group(1)), int(match.group(2))


def select_cuda_matrix(cuda_version: str | None) -> CudaMatrix | None:
    """Pick the CUDA wheel matrix, or None when the version is unsupported/unparseable."""
    parsed = parse_cuda_version(cuda_version)
    if parsed is None:
        return None
    major, minor = parsed
    if (major, minor) < MIN_CUDA:
        return None
    if major > 12 or (major == 12 and minor >= 6):
        return MATRICES["cu126"]
    if major == 12 and minor >= 4:
        return MATRICES["cu124"]
    if major == 12:
        return MATRICES["cu121"]
    return MATRICES["cu118"]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Select the UniRig CUDA dependency matrix for a driver CUDA version")
    parser.add_argument("cuda_version", nargs="?", help="driver-supported CUDA version, for example 12.6")
    parser.add_argument("--shell", action="store_true", help="print eval-able shell assignments (used by install.sh)")
    args = parser.parse_args(argv)
    matrix = select_cuda_matrix(args.cuda_version)
    if matrix is None:
        if not args.shell:
            print(
                json.dumps(
                    {
                        "ok": False,
                        "cuda": args.cuda_version,
                        "error": f"unsupported CUDA version (need >= {MIN_CUDA[0]}.{MIN_CUDA[1]})",
                    },
                    ensure_ascii=False,
                )
            )
        return 1
    if args.shell:
        for key, value in matrix.shell_vars().items():
            print(f"{key}={shlex.quote(value)}")
        return 0
    print(json.dumps({"ok": True, "cuda": args.cuda_version, **asdict(matrix)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
