# 发布流程

UniRigFlow 的发行包只包含本项目代码（MIT）与随包分发的 Blender 后处理脚本 / UniRig 配置。
**任何权重、UniRig 上游源码、Blender 二进制、虚拟环境都不进入 sdist / wheel / GitHub Release 附件。**

## 版本号位置

发布前同时修改两处并保持一致（`tests/test_packaging.py` 会校验）：

1. `pyproject.toml` 的 `[project].version`
2. `src/unirigflow/__init__.py` 的 `__version__`

如果本次升级了固定的上游引用（UniRig commit / HuggingFace revision / OPT revision），还需同步：

- `src/unirigflow/weights.py`（常量与 sha256）
- `THIRD_PARTY_NOTICES.md` 的固定版本表
- `docs/install-matrix.md` 的固定上游版本与权重清单
- `README.md` / `PLAN.md` 中的对应描述
- `CHANGELOG.md`：把 `[Unreleased]` 整理为 `[0.1.0] - YYYY-MM-DD`（或把 `[Unreleased]` 保留给下一版本并新增该版本小节）

## 本地构建与校验（不需要凭据）

```bash
uv build --out-dir dist
.venv/bin/python scripts/check_dist.py dist
```

`scripts/check_dist.py` 会检查：

- wheel / sdist 是否包含 `fix_rig.py`、`unirig_configs/*.yaml`、`backends/run_unirig.py`、
  `LICENSE` 与 `THIRD_PARTY_NOTICES.md`；
- 版本号是否与 `pyproject.toml` 一致；
- 是否混入了禁用内容（`.ckpt` / `.safetensors` / `.pth` / `.pt` / `.onnx` / 原生库与可执行文件、
  `unirig-venv` / `.venv` / `__pycache__` / `models--` / `workspace/out`）。

再用干净 venv 安装 wheel 并启动真实 stdio 子进程验证入口：

```bash
uv venv --python 3.12 /tmp/unirigflow-verify
uv pip install --python /tmp/unirigflow-verify/bin/python dist/*.whl
/tmp/unirigflow-verify/bin/python scripts/verify_install.py
```

脚本会调用 `unirigflow-doctor --json`，再通过 fastmcp 的 stdio 客户端启动 `unirigflow-mcp`，
检查 6 个工具与 `list_jobs` 返回；不访问 GPU/Blender/网络。

CI（`.github/workflows/ci.yml`）对每次 push / PR 也会执行同样构建、`check_dist.py` 与
`verify_install.py`。

## 打 tag 与 GitHub Release

版本号与文档提交到 `main` 后：

```bash
git tag -a v0.1.0 -m "UniRigFlow 0.1.0"
git push origin main --follow-tags
```

推送 `v*` tag 会触发 `.github/workflows/release.yml`：

1. `build` 任务：检出 tag，校验 tag 与包版本一致（`v0.1.0` ↔ `version = "0.1.0"`），
   ruff + pytest，`uv build`，`scripts/check_dist.py`，干净 venv 安装 + `scripts/verify_install.py`，
   上传 `dist` artifact。
2. `release` 任务：用 `gh release create` 创建 / 更新 GitHub Release，只附加
   `dist/unirigflow-<version>-py3-none-any.whl` 与 `dist/unirigflow-<version>.tar.gz`。
3. `publish-pypi` 任务（可选，默认跳过）：仅当仓库变量 `PUBLISH_TO_PYPI=true` 时执行。

也可以在 GitHub Actions 页面用 `workflow_dispatch` 输入已存在的 tag 重跑发布流程。

## 发布到 PyPI（需要维护者账号操作）

PyPI 上没有自动创建的凭据；首次发布需要维护者完成一次配置：

1. 在 PyPI 创建项目（或通过首次手动上传自动创建），在项目的 **Publishing / Trusted publishers**
   添加 GitHub Actions trusted publisher：
   - Owner / Repository: `huangsongyuan / UnirigFlow`
   - Workflow filename: `release.yml`
   - Environment name: `pypi`
2. 在 GitHub 仓库 Settings → Environments 创建 `pypi`（可按需加保护规则）。
3. 在 GitHub 仓库 Settings → Secrets and variables → Actions → Variables 设置
   `PUBLISH_TO_PYPI = true`。
4. 打 tag 触发 `release.yml`，`publish-pypi` 通过 OIDC 信任发布，无需保存 PyPI token。

首次也可以在本地手动发布（需要维护者自己的 PyPI API token，不要写进仓库）：

```bash
uv publish dist/*
# 或
.venv/bin/python -m pip install twine && .venv/bin/python -m twine upload dist/*
```

## 发布前检查清单

- [ ] `pyproject.toml` 与 `src/unirigflow/__init__.py` 版本一致
- [ ] `CHANGELOG.md` 已更新（`.github/release.yml` 提供 GitHub Release 分类）
- [ ] `THIRD_PARTY_NOTICES.md` 顶部非官方声明与固定版本表已更新
- [ ] `uv build` + `scripts/check_dist.py` + `scripts/verify_install.py` 通过
- [ ] `.venv/bin/ruff check .` 与 `.venv/bin/python -m pytest` 通过
- [ ] Release 附件只有 wheel 与 sdist（不含权重、Blender、UniRig 源码）
- [ ] Release notes 保留非官方声明与硬件说明（`rig_character` 需要 Linux/WSL2 + NVIDIA，真实 GPU 实测状态见 `docs/install-matrix.md`）

## 尚未自动化的部分

- PyPI 实际发布与 GitHub Release 创建/公开需要维护者的账号或仓库权限；本仓库只能准备配置、工作流与本地模拟校验。
- `install.ps1` 的 WSL 引导未在 Windows 实机执行验证（本机无 `pwsh`）；`docs/wsl.md` 的实机验证同样依赖 Windows + WSL2 + NVIDIA 环境。
