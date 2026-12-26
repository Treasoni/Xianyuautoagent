# 项目架构

## 技术栈

协作工具依赖 Git 和 Python 3.10+，Rulesync 版本由 `.ai/rulesync.lock.json` 固定。业务技术栈待确定。

## 目录与模块

`.ai/` 保存规则、技能和工作流，Rulesync 根据 `rulesync.jsonc` 生成各客户端配置。`docs/ai/` 保存可共享的任务和交接信息，`.learnings/` 仅保存在本地。

## 扩展与验证

运行 `py -3 .ai/agent.py check` 验证协作配置。业务检查尚未配置。公共配置维护见[同步指南](../../.ai/guides/sync.md)。
