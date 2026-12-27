import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from unirigflow.cuda_matrix import MATRICES, parse_cuda_version, select_cuda_matrix

REPO = Path(__file__).resolve().parents[1]


def test_parse_cuda_version_from_plain_and_nvidia_smi_text():
    assert parse_cuda_version("12.6") == (12, 6)
    assert parse_cuda_version("11.8.0") == (11, 8)
    assert parse_cuda_version("| NVIDIA-SMI 570.00  Driver Version: 570.00  CUDA Version: 12.6 |") == (12, 6)
    for bad in (None, "", "unknown", "12"):
        assert parse_cuda_version(bad) is None


@pytest.mark.parametrize(
    ("cuda", "tag"),
    [
        ("13.0", "cu126"),
        ("12.9", "cu126"),
        ("12.6", "cu126"),
        ("12.5", "cu124"),
        ("12.4", "cu124"),
        ("12.3", "cu121"),
        ("12.0", "cu121"),
        ("11.9", "cu118"),
        ("11.8", "cu118"),
    ],
)
def test_select_cuda_matrix(cuda, tag):
    matrix = select_cuda_matrix(cuda)
    assert matrix is not None
    assert matrix.tag == tag
    assert matrix is MATRICES[tag]


@pytest.mark.parametrize("cuda", ["11.7", "10.2", "9.0", "", None, "garbage"])
def test_select_cuda_matrix_rejects_old_or_invalid(cuda):
    assert select_cuda_matrix(cuda) is None


def test_matrix_pins_match_readme_matrix():
    expected = {
        "cu126": ("torch==2.7.1+cu126", "torchvision==0.22.1+cu126", "spconv-cu126==2.3.8", "2.1.2+pt27cu126", "1.6.3+pt27cu126", "https://data.pyg.org/whl/torch-2.7.0+cu126.html"),
        "cu124": ("torch==2.6.0+cu124", "torchvision==0.21.0+cu124", "spconv-cu124==2.3.8", "2.1.2+pt26cu124", "1.6.3+pt26cu124", "https://data.pyg.org/whl/torch-2.6.0+cu124.html"),
        "cu121": ("torch==2.5.1+cu121", "torchvision==0.20.1+cu121", "spconv-cu121==2.3.8", "2.1.2+pt25cu121", "1.6.3+pt25cu121", "https://data.pyg.org/whl/torch-2.5.0+cu121.html"),
        "cu118": ("torch==2.5.1+cu118", "torchvision==0.20.1+cu118", "spconv-cu118==2.3.8", "2.1.2+pt25cu118", "1.6.3+pt25cu118", "https://data.pyg.org/whl/torch-2.5.0+cu118.html"),
    }
    assert set(MATRICES) == set(expected)
    for tag, values in expected.items():
        m = MATRICES[tag]
        assert (m.torch, m.torchvision, m.spconv, m.scatter, m.cluster, m.pyg_index) == values
    doc = (REPO / "docs" / "install-matrix.md").read_text(encoding="utf-8")
    for values in expected.values():
        for value in values:
            assert value in doc, value


def _run_module(*args):
    return subprocess.run(
        [sys.executable, "-m", "unirigflow.cuda_matrix", *args],
        cwd=REPO,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )


def test_cli_json_and_shell_output():
    proc = _run_module("12.6")
    assert proc.returncode == 0
    assert '"tag": "cu126"' in proc.stdout

    proc = _run_module("--shell", "11.8")
    assert proc.returncode == 0
    parsed = {}
    for line in proc.stdout.strip().splitlines():
        key, value = line.split("=", 1)
        parts = shlex.split(value)
        parsed[key] = parts[0] if parts else ""
    matrix = MATRICES["cu118"]
    assert parsed == {
        "TAG": "cu118",
        "TORCH_SPEC": matrix.torch,
        "TORCHVISION_SPEC": matrix.torchvision,
        "SPCONV_SPEC": matrix.spconv,
        "SCATTER_VERSION": matrix.scatter,
        "CLUSTER_VERSION": matrix.cluster,
        "PYG_INDEX": matrix.pyg_index,
    }
    for key, value in parsed.items():
        assert "\n" not in value and ";" not in value and "$(" not in value, (key, value)


def test_cli_rejects_unsupported_version():
    proc = _run_module("10.2")
    assert proc.returncode == 1
    assert '"ok": false' in proc.stdout
    proc = _run_module("--shell", "10.2")
    assert proc.returncode == 1
    assert proc.stdout == ""


def _fake_tool_dir(tmp_path: Path, cuda: str) -> Path:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    uname = bin_dir / "uname"
    uname.write_text(
        "#!/usr/bin/env bash\n"
        'case "$1" in\n'
        "  -s) echo Linux ;;\n"
        "  -m) echo x86_64 ;;\n"
        "  *) echo Linux ;;\n"
        "esac\n",
        encoding="utf-8",
    )
    nvidia_smi = bin_dir / "nvidia-smi"
    nvidia_smi.write_text(
        "#!/bin/sh\n"
        'case "$*" in\n'
        '  -L) echo "GPU 0: Fake RTX 4090" ;;\n'
        '  *--query-gpu=name,memory.total*) echo "Fake RTX 4090, 24564 MiB" ;;\n'
        f'  *) echo "| NVIDIA-SMI 570.00  Driver Version: 570.00  CUDA Version: {cuda} |" ;;\n'
        "esac\n",
        encoding="utf-8",
    )
    uname.chmod(0o755)
    nvidia_smi.chmod(0o755)
    return bin_dir


@pytest.mark.skipif(shutil.which("bash") is None, reason="bash not available")
@pytest.mark.parametrize(
    ("cuda", "tag"),
    [("12.6", "cu126"), ("12.4", "cu124"), ("12.0", "cu121"), ("11.8", "cu118")],
)
def test_install_sh_dry_run_prints_matrix_without_touching_data_dir(tmp_path, cuda, tag):
    bin_dir = _fake_tool_dir(tmp_path, cuda)
    data_dir = tmp_path / "data-should-not-exist"
    env = os.environ.copy()
    env["PATH"] = f"{bin_dir}{os.pathsep}{env.get('PATH', '')}"
    env["UNIRIGFLOW_DATA_DIR"] = str(data_dir)
    proc = subprocess.run(
        ["bash", "install.sh", "--dry-run", "--with-weights"],
        cwd=REPO,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    out = proc.stdout + proc.stderr
    assert f"CUDA {cuda} -> {tag}" in out
    assert "dry-run" in out
    assert "6793c6640ff0" in out
    assert "5.5 GiB" in out
    assert not data_dir.exists(), "dry-run must not create the data dir"


@pytest.mark.skipif(shutil.which("bash") is None, reason="bash not available")
def test_install_sh_dry_run_old_cuda_warns_and_exits_zero(tmp_path):
    bin_dir = _fake_tool_dir(tmp_path, "10.2")
    data_dir = tmp_path / "data-should-not-exist"
    env = os.environ.copy()
    env["PATH"] = f"{bin_dir}{os.pathsep}{env.get('PATH', '')}"
    env["UNIRIGFLOW_DATA_DIR"] = str(data_dir)
    proc = subprocess.run(
        ["bash", "install.sh", "--dry-run"],
        cwd=REPO,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    out = proc.stdout + proc.stderr
    assert "过旧" in out and "跳过 UniRig 后端" in out
    assert "UniRig 依赖矩阵" not in out
    assert not data_dir.exists()


@pytest.mark.skipif(shutil.which("bash") is None, reason="bash not available")
def test_install_sh_help_mentions_dry_run():
    proc = subprocess.run(["bash", "install.sh", "--help"], cwd=REPO, capture_output=True, text=True, timeout=30, check=False)
    assert proc.returncode == 0
    assert "--dry-run" in proc.stdout
