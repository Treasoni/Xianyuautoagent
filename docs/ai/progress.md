# 当前开发进度

## 已完成

T-01 已接入 Codex 和 Claude Code，配置 Git 远程仓库、敏感文件忽略规则及首次同步说明。

T-02 已完成 M1–M7 本地候选版开发、自动化验收及操作说明。Windows 便携包和部署源码包仅在本机生成，不纳入 Git。

T-03 已按授权核查首版提交范围。main 分支同步范围为业务代码、测试、配置样例、构建脚本与文档，使用 GitHub 隐私邮箱。

## 正在进行

参见[任务表](tasks.md)。交接时关联任务编号与实际改动。

## 验证记录

T-01 执行 `py -3 .ai/agent.py doctor` 和 `py -3 .ai/agent.py check` 均通过。将暂存文件导出到空目录后，`sync --offline` 和 `check --offline` 均通过。

`git check-ignore` 验证了 28 个敏感路径，模板的 `audit-secrets.sh --staged --project --strict` 扫描通过。`git diff --cached --check` 提示模板自带的三个 prompt-cache-optimizer 文件存在末尾空白，保留上游原文。T-01 当时尚无业务代码。

T-02 已执行 `py -3 .ai/agent.py verify --run development T-02`，五项通过。后端 49 项，前端 16 项，类型与生产构建、打包静态检查、浏览器交易与后台流程通过。独立源码包安装及 Windows 解压运行通过。详见[验收记录](acceptance.md)。

T-03 提交前重跑 `py -3 .ai/agent.py verify`，五项通过。核对 63 个文件的索引内容，使用 detect-secrets 1.5.0 离线扫描并人工检查命中项。命中内容包括合成测试数据和登录表单字段，未发现真实凭据或私人文件。已检查 `git check-ignore`、`git diff --cached --check` 及远程分支起点。

## 当前问题

容器实测、第二台 Windows 机器、真实外部服务和 24 小时连续运行未验证。详见[已知问题](issues.md)。

## 下一步

在目标主机复验 Docker 与持续运行。接入真实闲鱼前，另行确认账号资质、授权接口、数据边界和真实履约的对账机制。
