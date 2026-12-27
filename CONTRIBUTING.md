# 贡献指南

感谢参与 UniRigFlow！开始前请先读 [README.md](README.md)、[PLAN.md](PLAN.md) 与
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。

## 基本原则

- **非官方**：不要暗示本项目与 VAST-AI（UniRig）、Blender Foundation 或任何客户端厂商有关联或获其背书。
- **不提交分发物**：模型权重（`.ckpt` / `.safetensors` 等）、UniRig 上游源码、Blender 二进制、虚拟环境、
  `workspace/` 下的用户产物都不要提交进仓库。
- **许可证**：本仓库代码为 MIT。涉及第三方代码或资源时，确认许可兼容并在 PR 中说明。
- **安全边界**：
  - 所有文件访问必须走 `safety.resolve_in_workspace` 白名单（拒绝 symlink 逃逸）。
  - 子进程禁止 `shell=True`，参数用 list 传递，环境变量最小化。
  - 重任务（UniRig / Blender）必须获取 `heavy.lock` 并支持 `cancel_event`。
  - 错误统一用 `ToolError(code, message, hint=..., log_tail=...)`，工具返回 dict。
  - 不要在 issue / PR / 日志中粘贴密钥、token 或个人路径信息。

## 开发环境

需要 Python 3.11+（推荐 3.12）与 `uv`。

```bash
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -e ".[dev]"
.venv/bin/ruff check .
.venv/bin/python -m pytest --cov=unirigflow --cov-report=term-missing
```

CI 会在 Python 3.11 / 3.12 / 3.13 上运行测试矩阵并在 3.12 上传覆盖率报告。
- 单元测试默认不依赖 GPU / Blender。
- 有 Blender 4.2+ 时会自动运行 `@pytest.mark.blender` 用例；没有时自动跳过。
- GPU 集成测试默认跳过：`UNIRIGFLOW_RUN_GPU_TESTS=1 .venv/bin/python -m pytest tests/test_gpu_integration.py -m gpu -s`（需要 Linux/WSL2 + NVIDIA + 已安装后端与权重）。
- 依赖安装慢时可在 `uv pip install` 加 `-i https://pypi.tuna.tsinghua.edu.cn/simple` 等镜像。

## 提交前检查

```bash
.venv/bin/ruff check .
.venv/bin/python -m pytest
uv build --out-dir dist && .venv/bin/python scripts/check_dist.py dist
```

修改了打包/入口/客户端示例时，再按 [docs/releasing.md](docs/releasing.md) 做一次干净 venv 安装验证
（`scripts/verify_install.py`）。

## 代码约定

- 面向 Python 3.11+，类型标注使用 `from __future__ import annotations` 风格与内置泛型。
- 路径/输出名/子进程相关改动请补单元测试；不要用 mock 替换 `resolve_in_workspace` 的安全逻辑本身。
- 新环境变量须同时更新 `config.py`、`README.md`、`PLAN.md`、`docs/install-matrix.md` 与相关测试。
- 修改固定上游版本（UniRig commit、HuggingFace revision、sha256）时同步 `weights.py`、
  `THIRD_PARTY_NOTICES.md`、`docs/install-matrix.md`。
- 文档使用中文，与现有 README / docs 风格一致。

## 提交 PR

1. 从 `main` 创建分支，保持改动聚焦。
2. 说明改了什么、为什么、如何验证（命令与结果）；涉及 UI/Blender 输出时可附截图或报告。
3. 确认没有提交权重、Blender 二进制、虚拟环境或密钥。
4. 填写 [PR 模板](.github/PULL_REQUEST_TEMPLATE.md)。
