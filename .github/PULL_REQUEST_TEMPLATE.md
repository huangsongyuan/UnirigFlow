## 改动内容

<!-- 简述改了什么、为什么。关联 issue：Fixes #... -->

## 变更类型

- [ ] 修复 bug
- [ ] 新功能 / 工具或后端改进
- [ ] 文档 / 安装 / 分发
- [ ] 测试 / CI / 重构

## 如何验证

<!-- 贴出运行的命令与结果；Blender 相关可附报告或截图 -->

```bash
.venv/bin/ruff check .
.venv/bin/python -m pytest
```

## 检查清单

- [ ] 已更新相关文档（README / PLAN / docs）与测试
- [ ] 未提交模型权重、UniRig 上游源码、Blender 二进制、虚拟环境、`workspace/` 产物或任何密钥
- [ ] 新文件访问走 `safety.resolve_in_workspace`；子进程未使用 `shell=True`
- [ ] 重任务使用 `heavy.lock` 并支持 `cancel_event`；错误使用 `ToolError`
- [ ] 若修改版本号或打包配置：`pyproject.toml` 与 `src/unirigflow/__init__.py` 一致，且 `check_dist.py` 通过
- [ ] 提交信息与 PR 描述不暗示本项目与上游/客户端厂商有关联或获其背书
