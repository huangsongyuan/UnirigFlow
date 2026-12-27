# 安全策略

## 支持的版本

| 版本 | 是否接收安全修复 |
|---|---|
| 0.1.x（当前开发线） | 是 |

## 报告漏洞

请**不要**通过公开 issue 报告安全问题。请使用 GitHub 私密漏洞报告：

<https://github.com/huangsongyuan/UnirigFlow/security/advisories/new>

报告中请尽量包含：

- 受影响版本 / commit 与平台（Linux / WSL2 / macOS，Python 版本）
- 复现步骤或最小 PoC（不要附带真实密钥、模型权重或私有资产）
- 影响评估（例如路径逃逸、任意文件读写、命令注入、拒绝服务）

我们会在确认后尽快回复并协调修复与披露时间。

## 范围

重点关注：

- `UNIRIGFLOW_WORKSPACE` 路径白名单绕过（例如 symlink / 相对路径 / 大小写 / Unicode 逃逸）
- 输出名清理或输入扩展名校验绕过
- 子进程参数注入（`safety.run_process` 与各 backend 调用）
- 服务日志 / job 记录泄露敏感信息，或 job id 路径穿越
- 并发锁 / 取消机制的竞态导致越权或数据损坏

不在本项目范围内：

- UniRig 上游、Blender、模型权重、PyTorch/spconv/PyG 等第三方组件本身的漏洞（请报告给对应上游）
- 需要攻击者已具备本机同一用户任意代码执行权限的问题
- macOS 上 `rig_character` 不可用等预期限制（见文档）

## 安全设计摘要

- 所有工具入参路径经 `resolve_in_workspace` 解析并限制在 workspace 内；输出名经过清理。
- 子进程不使用 shell，参数以列表传递，环境变量最小化；超时或取消时终止整个进程组。
- 重任务通过文件锁串行化；job 记录写在 `<data_dir>/jobs` 且校验 id 格式。
- 运行期工具不联网；只有 `scripts/fetch_weights.py` 与安装脚本访问网络，并按固定 revision + sha256 校验权重。
- 仓库与发布包不含模型权重、Blender 二进制或凭据。
