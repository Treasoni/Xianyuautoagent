# Xianyuautoagent

当前仓库已配置 Codex 和 Claude Code 的协作环境，尚未添加闲鱼业务代码。

## 首次使用

需要 Git 和 Python 3.10 或更高版本。克隆后在仓库根目录运行以下命令，再重新加载客户端。

```powershell
py -3 .ai/agent.py sync
py -3 .ai/agent.py check
```

macOS 和 Linux 可将 `py -3` 换成 `python3`。首次同步会按需下载并校验锁定版本的 Rulesync。只在信任项目代码时启用 Hook。

## 配置与隐私

- 修改共享规则和技能请编辑 `.ai/`，按[同步指南](.ai/guides/sync.md)重新生成客户端配置。
- 账号、Cookie 和令牌放在本地 `.env`，浏览器状态和私人数据放在 `data/`。示例文件仅使用占位符。
- 共享[任务表](docs/ai/tasks.md)和[进度](docs/ai/progress.md)中不要记录个人信息。提交前用 `git diff --cached` 检查内容。

协作配置来自 [Agent Template Kits](https://github.com/Treasoni/Agent-Template-Kits/tree/df8a024d9360f719f7a75d925e684ca89ac8e38f)，见[模板许可](.ai/LICENSE.txt)。
