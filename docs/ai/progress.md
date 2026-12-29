# 当前开发进度

## 进行中

暂无进行中的开发任务。

## 已完成

T-25 完成 release P3。已将 T-23 与 T-24 的 53 个变更文件提交到 main。[提交 73a420f](https://github.com/Treasoni/Xianyuautoagent/commit/73a420f662edf9a6ddbeb690480874adac2043ea) 的标签触发 [Windows Release](https://github.com/Treasoni/Xianyuautoagent/actions/runs/52443507280)，构建与发布均成功。GitHub 已将 [v0.10.0](https://github.com/Treasoni/Xianyuautoagent/releases/tag/v0.10.0) 列为最新正式版。正式 ZIP 的 SHA-256 为 `18ae8b5f0aa433eb064edf1d81b39a54a9b634a559ad02ae4e6a13335210a7cd`。

T-25 已审阅验收配置，运行 `python .ai/agent.py verify --run release T-25`，后端 665 项、前端 116 项、生产构建、打包配置和桌面与窄屏回归均通过。另运行 `actionlint`、`pip check`、`git check-ignore`、`git diff --cached --check` 及 `detect-secrets scan --no-verify --all-files`。核对了 GitHub 隐私邮箱、标签下 226 个文件、源码包清单、候选包与正式包，未发现私人文件或真实凭据。旧版图文指南与 v0.8.0 一致。命中项经复核为合成样例、密码输入控件、校验值与上游浏览器驱动中的固定片段。

T-25 已从正式发布页下载两个附件，校验文件和 GitHub 摘要均相符。复核 292 个 ZIP 条目及内嵌模块，30 个项目模块的字节码与本机候选包一致。前端资源在归一化构建标识和换行后匹配。运行 `python scripts/browser-test.py --zip build/t25-assets/Yuban-Windows-x64.zip`，启动、桌面与窄屏、接管、恢复和模拟交易通过。临时脚本 `build/t25_upgrade.py` 和 `build/t25_upgrade09.py` 验证从公开 v0.8.0 及本地 v0.9.0 升级，保留管理员登录、档案、规格、规则与暂停状态，未自动开启发现、监听或接待。

本次发布未登录真实账号或执行平台交易，未验证 Docker 镜像、实际交易授权或连续七天运行。维护者后续先以仅拟稿验证测试会话。升级前停服并保留完整数据副本，若启动、数据或回复异常，暂停并断开值守，另存新版数据，在独立目录使用 v0.8.0 和升级前快照回退，核清订单、回执及库存后再恢复。

T-24 v0.10.0 本地候选版已完成 P5 交接。新增[新客接待](../reception.md)与[交易审批和分件核对](../fulfillment.md)。每次登录独立开启，默认手动。离线覆盖首问与旧未读增量、三标签轮换、规则失效、规格和数量变化、一次澄清、连续议价、人工接管、回显与断线、过期核单及重复回执。交易由外部授权程序执行。升级前停服备份，停用接待可恢复手动模式，降级前核对未完成交易与库存。

官网只读联调确认了本人扫码、会话列表时间栏、选中状态、输入框及商品卡片。经单独确认仅打开指定测试聊天。首次规则未认出商品区，按实测结构修正后在同一页成功提取有效编号，仅输出有无识别结果。已关闭临时窗口，未保存私信、发送消息或操作订单。下一步先用许可的测试咨询验证仅拟稿，再分别验证自动回复与多标签长时运行。外部授权交易实测及 Docker 未覆盖。

已审阅 `.ai/verification.json`，运行 `python -X utf8 .ai/agent.py verify --run development T-24`，五项通过。后端 665 项，前端 116 项，应用构建、打包静态检查和桌面与窄屏浏览器回归均通过，后端有一项 Starlette 测试客户端弃用警告。运行 `powershell.exe -NoProfile -ExecutionPolicy Bypass -File scripts/package.ps1 -Versioned` 及 `python -X utf8 scripts/browser-test.py --zip dist/v0.10.0/Yuban-Windows-x64.zip` 通过，已检查驱动、包内指南及解压启动。源码清单核对 133 项，`git diff --check` 通过。保留原 T-23 改动，未提交、推送或发布。

T-01 已接入 Codex 和 Claude Code，配置 Git 远程仓库、敏感文件忽略规则及首次同步说明。

T-02 已完成 M1–M7 本地候选版开发、自动化验收及操作说明。Windows 便携包和部署源码包仅在本机生成，不纳入 Git。

T-03 已按授权核查首版提交范围。main 分支同步范围为业务代码、测试、配置样例、构建脚本与文档，使用 GitHub 隐私邮箱。

T-04 已增加[图文使用手册](../user-guide.md)与 15 张模拟环境截图，并在 README 放置入口。仓库同时提供[离线网页版](../Yuban-Guide.html)和 [PDF 打印版](../../output/pdf/Yuban-Guide.pdf)。

T-06 新增 Windows Release 工作流、版本校验及回归测试。README 和三种格式的手册均说明如何下载 ZIP、完整解压并启动程序。

T-07 已发布 [v0.1.0](https://github.com/Treasoni/Xianyuautoagent/releases/tag/v0.1.0)，包含 Windows x64 便携包和 SHA-256 校验文件。首次构建在卖家回复测试失败，没有生成 Release。确认未发布且标签仍指向原提交后，将本次新建的标签从 `d95f03e` 更新到修正测试后的 `879d17d`。[正式构建与发布](https://github.com/Treasoni/Xianyuautoagent/actions/runs/52066020423)均通过。

T-08 修正卖家接管的测试时序，等待正确角色的输入框就绪，保留发消息和回显断言。程序本身没有改动。

T-09 已完成 development P5 交接，形成 v0.2.0 本地候选版。三入口、独立多店档案、八项核验、五类商品预演、本地报价和暂停保护可在无凭据条件下使用。已提供[入门说明](../assist-guide.md)。发布跟踪见 T-10。

T-10 已完成 release P3。[v0.2.0](https://github.com/Treasoni/Xianyuautoagent/releases/tag/v0.2.0) 对应提交 `74a60fc`。[Windows Release](https://github.com/Treasoni/Xianyuautoagent/actions/runs/52071528097) 成功构建、验证并发布 ZIP 与校验文件。便携包为本地辅助客服和模拟交易版，不含真实闲鱼授权。

T-11 完成 development P5 交接。v0.3.0 本地候选包新增按规格手工核对和可选的闲管家单店逐笔查询。核对支付、退款与金额，不写平台。未使用真实凭据或交易数据联调，第二阶段的实店验收仍受授权条件限制。使用方法见[文档第 5、6 节](../assist-guide.md)。

T-12 已核查 T-11 的代码、文档及 Windows 便携包。main 同步范围为 30 个项目文本文件，使用 GitHub 隐私邮箱。便携包仅留本机，未创建版本标签或 Release。

T-13 完成 development P5 交接。[个人卖家助手](../personal-seller.md)支持本人打开消息页、选择脱敏文字、按已发报价继续拟稿和手动接管。新增[规格关联与议价核对](../reconcile.md)、可选的单店识别与核验、[加密备份与恢复](../vault.md)。真实店铺联调待授权。

T-14 完成 release P3。[v0.4.0](https://github.com/Treasoni/Xianyuautoagent/releases/tag/v0.4.0) 对应 main 上的提交 `8197e36`。[Windows Release](https://github.com/Treasoni/Xianyuautoagent/actions/runs/52081609438) 已构建、测试并发布 Windows x64 便携包和校验文件。发布不授予真实平台操作权限。

T-15 完成 development P5。独立实现[自动值守](../duty.md)，支持本地试聊及可选的同机消息、交付接入。只要消息回执不确定，就停止继续报价。相同订单在重启后不得重发。Windows v0.5.0 候选包保存在本地，未提交或发布。

T-16 完成 release P3。[v0.5.0](https://github.com/Treasoni/Xianyuautoagent/releases/tag/v0.5.0) 对应 main 上的提交 `79c66cb`。[Windows Release](https://github.com/Treasoni/Xianyuautoagent/actions/runs/52087659856) 首次在桌面连续导航时超时，跳过发布。在同一提交重跑全部检查后通过，已发布并复验 ZIP 和校验文件。

T-17 完成 development P5。v0.6.0 Windows 本地候选版新增[个人账号扫码登录](../login.md)、档案关联、断开、解除和打开官网消息。真实账号由本人扫码确认，识别模块已实测，测试窗口已关闭。未保留可复用的登录态，未推送发布。

T-18 完成 release P3。已将提交 `dfb364a` 推送至 main，标签 [v0.6.0](https://github.com/Treasoni/Xianyuautoagent/releases/tag/v0.6.0) 指向该提交。[Windows Release](https://github.com/Treasoni/Xianyuautoagent/actions/runs/52255022031) 构建并测试后发布 ZIP 和校验文件。已从公开页面下载复验。

T-19 完成 development P5。v0.7.0 Windows 本地候选版在「个人卖家助手」加入[实时客服](../live.md)。每个专用窗口选定一个会话，对新消息拟稿，单独确认后发送或开启自动回复。支持本机模型选答、上下文、报价和人工接管。未提交、推送或发布。

T-20 复核 v0.7.0 候选版的隐私和提交范围。main 同步仅包含 46 个项目文本文件，使用 GitHub 隐私邮箱。便携目录、安装压缩包、源码压缩包和本机测试产物均留在本地。未创建标签或发布版本。

T-21 完成 development P5。参照 [xianyu-auto-reply 的规则和接管流程](../live.md)独立实现 v0.8.0 本地候选版。个人档案支持最多 3 个会话，加入通用关键词、发前等待、最近处理记录、全部接管与恢复仅拟稿。未提交、推送或发版。

T-22 完成 release P3。提交 [`4f0aa9b`](https://github.com/Treasoni/Xianyuautoagent/commit/4f0aa9b68bbfc95cd2fda714fd9ca6b440ad43d5) 已推送 main，同一提交上的标签 [v0.8.0](https://github.com/Treasoni/Xianyuautoagent/releases/tag/v0.8.0) 触发 [Windows Release](https://github.com/Treasoni/Xianyuautoagent/actions/runs/52284581541)。构建、解压测试与发布均成功，已从发布页下载并复核两个附件。

T-23 完成 development P5。已实现个人档案[新会话发现、持续监听与断线处理](../live.md)，生成本地 v0.9.0 Windows 候选版。真机完成单会话接收、规则拟稿和一次经授权确认的发送。无 Git 提交、推送或发布。

## 正在进行

参见[任务表](tasks.md)。交接时关联任务编号与实际改动。

## 验证记录

T-01 执行 `py -3 .ai/agent.py doctor` 和 `py -3 .ai/agent.py check` 均通过。将暂存文件导出到空目录后，`sync --offline` 和 `check --offline` 均通过。

`git check-ignore` 验证了 28 个敏感路径，模板的 `audit-secrets.sh --staged --project --strict` 扫描通过。`git diff --cached --check` 提示模板自带的三个 prompt-cache-optimizer 文件存在末尾空白，保留上游原文。T-01 当时尚无业务代码。

T-02 已执行 `py -3 .ai/agent.py verify --run development T-02`，五项通过。后端 49 项，前端 16 项，类型与生产构建、打包静态检查、浏览器交易与后台流程通过。独立源码包安装及 Windows 解压运行通过。详见[验收记录](acceptance.md)。

T-03 提交前重跑 `py -3 .ai/agent.py verify`，五项通过。核对 63 个文件的索引内容，使用 detect-secrets 1.5.0 离线扫描并人工检查命中项。命中内容包括合成测试数据和登录表单字段，未发现真实凭据或私人文件。已检查 `git check-ignore`、`git diff --cached --check` 及远程分支起点。

T-04 用已打包的 Windows 程序、独立临时数据库与 Playwright 核实第 01–07 节的主要流程，以及库存不足、补货、模拟回执超时和外发预览。自建季卡连续四次议价实测为 29、28、27、27 元。离线手册在 320、390、1340 像素宽度下无整页横向溢出，目录、图片放大和阅读进度有效。使用 pdftoppm 和 pypdf 检查 21 页 PDF、中文文字和 41 个内部链接。真实外发和 Docker 仍未实测。

T-05 逐张检查了 15 张截图及其元数据，核对手册正文、离线网页与 PDF 中的演练数据。清除 PDF 生成环境和时间信息后，用 pdftoppm 逐页比对 21 页渲染结果，并用 pypdf 核对正文和链接。提交前对暂存内容做离线敏感信息扫描，运行 `git diff --cached --check` 和 `python .ai/agent.py check --offline`。

T-06 已运行 `python .ai/agent.py verify --run development T-06`，后端 61 项、前端 16 项、生产构建、打包静态检查、浏览器流程均通过。`actionlint .github/workflows/windows-release.yml` 通过。用模拟 GitHub 响应验证标签发布、手动新建或复用标签、标签冲突和移动共五种情形。运行 `pwsh -File scripts/package.ps1` 和 `python scripts/browser-test.py --zip dist/Yuban-Windows-x64.zip`，实际解压启动并完成桌面、移动和管理流程。手动触发的云端路径未实测。

T-07 已运行 `python .ai/agent.py verify --run release T-07`，五项通过。通过 README 的公开下载链接取回 ZIP，文件大小 26,238,658 字节，`Get-FileHash` 结果与 `SHA256SUMS.txt` 一致。运行 `python scripts/browser-test.py --zip build/t07-assets/Yuban-Windows-x64.zip`，实际发布包解压、启动、交易、人工接管、退款与恢复均通过。首版没有旧包可回退，如发现阻断问题应停止分发，保留数据备份并另发修复版本。

T-08 再次运行 `python scripts/browser-test.py --zip dist/Yuban-Windows-x64.zip` 和 `python .ai/agent.py verify --run release T-07`，均通过。用 Playwright 在临时测试页面将切换卖家会话的事件延迟 600 毫秒后重跑，人工回复及后续退款流程通过。

T-09 执行 `python .ai/agent.py verify --run development T-09`，后端 127 项、前端 23 项、生产构建、打包静态检查和浏览器回归全部通过。后端有既有测试客户端弃用警告。执行 `pwsh -File scripts/package.ps1 -Versioned -SkipWebBuild` 和 `python scripts/browser-test.py --zip dist/v0.2.0/Yuban-Windows-x64.zip`，实际解压 EXE 后通过桌面、移动和管理流程。验证跨档案隔离、底价和运费计算、付款声明转人工、暂停恢复、模拟回调重放等。

T-09 使用临时测试脚本 `python build/t09_upgrade.py` 在独立目录运行新旧两版便携包。原管理员登录、已付款订单、旧回调重放、旧 JSON 恢复及辅助档案隔离均通过。检查 ZIP 文件清单、标准证书与运行库，未发现用户数据库、个人目录或私有配置。旧程序及其原有数据未用于测试。执行 `git diff --check` 未见空白错误。

T-10 已核对 41 个发布文件及提交身份，执行 `detect-secrets scan --no-verify --all-files`、`git diff --cached --check`、`actionlint .github/workflows/windows-release.yml` 和 `python .ai/agent.py verify --run release T-10`。扫描命中单元测试样例和密码输入框，人工复核未发现真实凭据。后端 127 项、前端 23 项、构建、打包检查及浏览器回归均通过。新增的 ZIP 检查会在发布前核对异常路径、常见私人文件和随包文档。

T-10 下载公开发布的 ZIP，大小 26,279,901 字节。SHA-256 与 GitHub 摘要和随包校验文件一致。复核 150 个压缩包条目及 1,552 个内嵌 Python 模块，未发现私人配置、数据库或真实密钥。执行 `python scripts/browser-test.py --zip build/t10-assets/Yuban-Windows-x64.zip`，桌面、移动尺寸和管理流程通过。出现升级异常时应停止新程序，由维护者使用 v0.1.0 和升级前完整数据副本恢复，保留新版档案另行核对。

T-11 运行 `python .ai/agent.py verify --run development T-11`，后端 175 项、前端 34 项、生产构建、打包静态检查和浏览器回归均通过，保留已有测试客户端弃用警告。通过模拟传输验证授权、查询前后复核、金额与状态、跨店拒绝、撤销、在途暂停以及对日志和备份的隔离。浏览器用合成响应测试确认、取消和断开。首次回归遇到旧弹窗退出时的匹配歧义，等待其关闭后完整回归通过。

T-11 运行 `pwsh -File scripts/package.ps1 -Versioned -SkipWebBuild` 和 `python scripts/browser-test.py --zip dist/v0.3.0/Yuban-Windows-x64.zip`，通过 Windows 实际解压、桌面和移动尺寸验收。临时脚本 `python build/t11_upgrade.py` 用两版程序及临时库验证从 0.2.0 升级后登录、档案、规格、暂停和离线核对。核查本地 ZIP 文件与内嵌模块，离线扫描命中合成登录测试，未发现个人资料。未接入真实服务商。

T-12 从暂存区导出本次变更，运行 `detect-secrets scan --no-verify --all-files` 并人工复核。唯一命中为登录测试的模拟密码。用 `git check-ignore` 核实本地凭据、数据库、浏览器资料和打包目录的忽略规则，执行 `git diff --cached --check`。核对 ZIP 的 SHA-256、146 个条目、解压后的 140 个文件与 1,554 个内嵌模块，未发现私人文件或真实凭据。

T-12 沙箱内测试受本机套接字限制，在沙箱外运行 `python .ai/agent.py verify`，后端 175 项、前端 34 项、生产构建、打包静态检查和浏览器回归均通过。保留测试客户端既有弃用警告。未使用真实订单或连接卖家服务。

T-13 执行 `python .ai/agent.py verify --run development T-13`，后端 227 项、前端 47 项、生产构建、打包静态检查、桌面与移动浏览器回归通过。服务商调用使用模拟传输，覆盖未授权阻断、身份变更、授权过期、在途撤销及跨会话隔离。用 `python scripts/soak.py --seconds 180` 模拟双店 360 笔交易、723 次付款回放和 3 次重启，重复交付及积压均为零。

T-13 用 `pwsh -File scripts/package.ps1 -Versioned -SkipWebBuild` 打包。执行 `python scripts/browser-test.py --zip dist/v0.4.0/Yuban-Windows-x64.zip`，解压启动 EXE 后通过浏览器回归，包含模拟向导、错误口令和暂停副本恢复。临时脚本 `python build/t13_upgrade.py` 验证从 0.3.0 升级保留登录、店铺、规格和暂停状态。核查 ZIP 摘要、149 个条目、143 个解压文件和 1,555 个内嵌模块，未发现真实凭据或私人资料。保留既有测试客户端弃用警告，打包报告可选时区及数据库驱动缺失，本机 SQLite 验收通过。

T-14 审核 48 个暂存文本和本地 Windows 包。执行 `detect-secrets scan --no-verify --all-files`、`git diff --cached --check`、`actionlint .github/workflows/windows-release.yml` 及 `python .ai/agent.py verify --run release T-14`。扫描命中为模拟登录测试，未发现真实凭据或私人文件。打包检查已覆盖 .yuban 等文件，16 个拒绝用例通过。后端 227 项、前端 47 项、构建、打包静态检查与浏览器回归均通过。

T-14 从正式发布页下载的 ZIP 为 26,344,188 字节。SHA-256 与 GitHub 摘要及随包校验文件一致。核查 153 个条目和 1,555 个内嵌模块，未见用户数据。执行 `python scripts/browser-test.py --zip build/t14-assets/Yuban-Windows-x64.zip` 验证桌面、移动尺寸和管理流程，通过临时脚本 `python build/t14_upgrade.py` 验证从公开版 v0.2.0 直接升级。若启动或数据异常，维护者应停止新版，在独立目录用上一稳定版和升级前完整数据副本恢复，另存新版数据供核对。

T-15 执行 `python .ai/agent.py verify --run development T-15`，后端 349 项、前端 60 项、类型检查、构建、打包静态检查、桌面和移动尺寸浏览器测试均通过。修复了恢复模拟数据时页面刷新可能提前收到 409 的问题。用本机 HTTP 测试端分别验证消息与交付权限、两轮议价、付款、卡密分配、重启后防重和回执核销。本机模型使用测试替身。

T-15 执行 `pwsh -File scripts/package.ps1 -SkipWebBuild -Versioned`、`python build/t15_upgrade.py`（本机临时脚本）和 `python scripts/browser-test.py --zip dist/v0.5.0/Yuban-Windows-x64.zip`，验证从 0.4.0 升级保留档案、规格、登录口令与暂停状态，默认不启用接入，解压版完整回归通过。核对 150 个 ZIP 条目和 1,559 个内嵌模块目录项，路径命中为与上一版相同的第三方依赖。保留既有 Starlette 弃用和打包可选依赖警告。未操作真实订单。

T-16 对 35 个待发布文本文件运行 `git diff --cached --check` 和 `detect-secrets scan --no-verify --all-files`，复核测试用示例邮箱与合成数据，检查提交身份、忽略规则和本地 ZIP。未发现私人文件或真实凭据。运行 `actionlint .github/workflows/windows-release.yml` 和 `python .ai/agent.py verify --run release T-16` 通过。后端 349 项、前端 60 项、生产构建、静态打包检查及浏览器回归通过，保留既有测试客户端弃用警告。

T-16 正式 ZIP 共 26,391,407 字节。用 `Get-FileHash` 核对 SHA-256 为 `19a32c07c38a429b8a7b67a65322995938d36e1eccdda055725255ae7dd3e5b1`，与 GitHub 资产摘要及校验文件一致。核查 154 个 ZIP 条目、1,559 个内嵌模块及随包说明。21 个自有程序模块与本机包一致。前端仅有编译标识、资源名和换行差异。额外 4 个文件为依赖的空安装标记，未见私人数据。

T-16 执行 `python scripts/browser-test.py --zip build/t16-assets/Yuban-Windows-x64.zip`，正式包解压启动、桌面和移动尺寸、接入回执、防重、暂停、备份与恢复均通过。临时脚本 `python build/t16_upgrade.py` 验证从正式 v0.4.0 升级，保留模拟档案、规格、登录与暂停状态，接入默认关闭。另用临时脚本 `python build/t16_navigation.py build/t16-assets/Yuban-Windows-x64.zip` 验证 288 次键盘与鼠标导航。未操作真实闲鱼账号或订单。

T-17 运行 `python .ai/agent.py verify --run development T-17`，后端 404 项、前端 74 项、类型检查、生产构建、打包静态检查和浏览器回归均通过。补测首次加载期间的登录占位、空链接、失效和换号。桌面导航等焦点交接后再执行下一次键盘操作。首次解压版回归遇到模拟恢复 409，已对短时后台工作做有界等待，数据变化仍拒绝恢复。新增两项并发测试均通过。

T-17 运行本机临时脚本 `python build/t17_live.py`，在独立窗口验证官方二维码和本人手机确认后的资料识别，连续五次匹配，随后关闭。未打开真实私信或操作订单。确认关联、重新核对、打开消息、重复档案、切号及过期使用离线页面和测试替身验证。工作台未存入本次真实账号。

T-17 执行 `python scripts/source-package.py`、`pwsh -File scripts/package.ps1 -Versioned -SkipWebBuild`、`python scripts/browser-test.py --zip dist/v0.6.0/Yuban-Windows-x64.zip`。临时脚本 `python build/t17_portable.py` 验证解压版启动、官网等待扫码和取消，`python build/t17_upgrade.py` 验证从 v0.5.0 升级后保留登录、档案、规格、暂停和值守规则，不自动建立关联。核对驱动与发行包记录，离线扫描的二进制命中为上游 Node 内嵌字符串。保留既有测试客户端弃用及可选时区和数据库驱动打包警告。

T-18 运行 `git check-ignore`、`git diff --cached --check`、`detect-secrets scan --no-verify --all-files`、`actionlint .github/workflows/windows-release.yml` 和 `python .ai/agent.py verify --run release T-18`。核对 37 个暂存文本、106 个本地源码包文件和 Windows 便携包，未发现真实凭据、个人资料或扫码残留。五项验证通过，包括后端 404 项、前端 74 项、构建、打包检查及浏览器回归。保留既有测试客户端弃用警告。

T-18 正式 ZIP 共 70,833,336 字节。运行 `Get-FileHash` 核实 SHA-256 为 `e40aed3a5760a00c42f968b7b8895338649850470dadc60137fc5fb9c5e1e9e2`，与 GitHub 资产摘要及随包校验文件一致。复核 289 个 ZIP 条目、1,658 个内嵌模块及 129 个驱动数据文件。23 个自有代码对象与本机包一致，前端仅有构建标识、资源名和换行差异。额外四个文件为空的安装标记，疑似凭据片段与上游驱动一致。

T-18 执行 `python scripts/browser-test.py --zip build/t18-assets/Yuban-Windows-x64.zip` 验证公开包的桌面与移动尺寸、备份恢复及管理流程。临时脚本 `python build/t18_upgrade.py` 验证从正式 v0.5.0 升级后保留管理员登录、店铺、规格、暂停及值守规则，默认不建立账号关联。测试只使用模拟数据，未在发布阶段重新登录真实账号。真实使用限制见[已知问题](issues.md)。

T-19 已运行 `python .ai/agent.py verify --run development T-19`，五项通过。后端 549 项、前端 86 项、类型检查与生产构建、打包检查、桌面和窄屏浏览器回归通过。断网测试页经真实 API、决策、输入框、回显及接管完成联测。覆盖历史消息不补发、相同文本多次到达、买家切换、手工输入、消息变更、发送不明、型号与出价区分、敏感内容过滤及审批失效。测试模型使用替身。

T-19 本机 `python build/t19_probe.py` 在本人扫码确认后验证本人资料、官网消息页、会话列表与未读标记的结构。未检测到选中的普通会话和输入框，未主动点选买家、采集私信正文或发送消息。已关闭临时浏览器。真实买家收发、回显及本机模型效果仍待验证。

T-19 已运行 `python scripts/source-package.py`、`pwsh -File scripts/package.ps1 -Versioned -SkipWebBuild`、`python scripts/browser-test.py --zip dist/v0.7.0/Yuban-Windows-x64.zip` 和临时脚本 `python build/t19_upgrade.py`。解压版回归及从 v0.6.0 升级验证通过，保留管理员登录、档案、规格、暂停与值守规则，默认无监听。运行 `actionlint .github/workflows/windows-release.yml`、`git diff --check`、`detect-secrets scan --no-verify --all-files` 并核对源码和便携包。未发现真实凭据和个人资料。依赖驱动的一处字符串匹配已与原版字节核对。保留既有测试客户端弃用和打包可选依赖警告。

T-20 运行 `git check-ignore`、`git diff --cached --check`、`detect-secrets scan --no-verify --all-files`、`actionlint .github/workflows/windows-release.yml` 和 `python .ai/agent.py check --offline`。离线比对源码包的 117 个文件、Windows 包的 286 个条目、解压目录的 275 个文件和 1661 个内嵌模块，核对文档、前端和驱动来源。命中项为合成测试样例与上游驱动中的内嵌片段，未发现真实个人数据或凭据。本次沿用 T-19 功能测试结果，未再次登录真实账号或发送消息。

T-21 运行 `python .ai/agent.py verify --run development T-21`，后端 576 项、前端 96 项、类型和生产构建、打包检查及桌面和窄屏浏览器回归均通过。使用断网网页和模拟会话验证三标签并发、同买家拦截、咨询和报价隔离、规则变更取消建议、退款转人工、恢复拟稿与全部接管。第一次界面回归中测试替身打开空白会话错误地增加了版本，已按实际协议修正并复验。Windows 沙箱内的回环测试阻塞后，在获批的本地临时环境重测通过。

T-21 运行 `python scripts/source-package.py`、`pwsh -File scripts/package.ps1 -Versioned -SkipWebBuild`、`python scripts/browser-test.py --zip dist/v0.8.0/Yuban-Windows-x64.zip` 及本机临时脚本 `python build/t21_upgrade.py`。新版解压运行和从 v0.7.0 升级通过，保留登录、档案、商品、规则和暂停状态，三个会话默认未监听。已执行 `actionlint`、`git diff --check` 和本地隐私检查，119 个源码包文件及 286 个便携包条目通过，未发现账号凭据或私人文件。保留既有测试客户端弃用和可选时区、数据库驱动打包警告。本次未联网登录真实账号，未测试实际消息投递。

T-22 执行 `git check-ignore`、`git diff --cached --check`、`detect-secrets scan --no-verify --all-files`、`actionlint .github/workflows/windows-release.yml` 和 `python .ai/agent.py verify --run release T-22`。五项检查通过，包括后端 576 项、前端 96 项、生产构建、打包配置及桌面和窄屏浏览器回归。既有测试客户端弃用提示仍在。核对 GitHub 隐私邮箱、42 个变更文件、119 项本地源码包、286 项本地便携包和 212 个标签文件，未发现真实凭据或私人数据。疑似凭据的驱动片段与上游文件一致，文档和测试中的联系方式为示例。

T-22 通过 `Get-FileHash` 核实正式 ZIP 共 70,892,607 字节，SHA-256 为 `cdf5e30e2bc475decf3163e8ed683366d5fc8e84cec36c79013b00df562c1e2a`，与 GitHub 资产摘要和随包校验文件一致。复查 290 个条目及 1,661 个内嵌 Python 模块。26 个自有代码对象与本机包逐字节一致，前端资源仅有构建标识、名称和换行差异，云端包多出的 4 个安装标记为空。

T-22 执行 `python scripts/browser-test.py --zip build/t22-assets/Yuban-Windows-x64.zip` 复验正式包启动、桌面和窄屏交互、备份恢复、人工接管及模拟交易。使用临时脚本 `python build/t22_upgrade06.py`、`python build/t22_upgrade.py` 测试从公开版 v0.6.0 及本地版 v0.7.0 升级，均保留本地管理员登录、档案、规格、规则和暂停状态，3 个会话初始均未监听。升级命令外层校验拼接错误已修正，固定摘要复跑通过。全程使用临时模拟数据，未登录真实账号或向买家发消息。

T-23 运行 `python .ai/agent.py verify --run development T-23`。回显改动后重新验证，后端 612 项、前端 106 项、生产构建、打包配置、桌面与窄屏浏览器回归五项通过。断网网页覆盖选取未读、首问拟稿、切换账号、断线和发送中断。模拟时钟推进 7 天，每 30 秒采样，累计 672 条模拟咨询和 672 次回显，检查限频和内存边界。主动退出、自然过期后重新登录、旧授权失效和手动接管均有测试。保留既有测试客户端弃用提示。

T-23 Windows 临时环境实测官网扫码、本人资料、未读与新增提示。普通浏览器和专用标签的选中状态相互独立。按授权定位唯一测试会话，首次选中尚未稳定，等待后再次选择并启动仅拟稿。确认收到新文字、按规则拟稿。经明确授权只尝试一次发送，官网出现对应文字，测试方确认手机收到。工作台没有确认回显，已安全停发。针对输入框自动聚焦和同一气泡重绘增加离线模拟，连续三次稳定后确认。未再次实发，原因和修正效果仍需独立实测。临时窗口已关，未操作订单。

T-23 执行 `python scripts/source-package.py`、`pwsh -File scripts/package.ps1 -Versioned -SkipWebBuild`、临时脚本 `python build/t23_upgrade.py`。从正式 v0.8.0 模拟升级保留本地管理员、档案、规格、规则、通用关键词及暂停状态，默认未开启发现和持续监听。源码压缩包 122 项、便携包 286 项与 1,662 个内嵌 Python 模块已检查，未发现私人文件或真实凭据。执行 `git diff --check`、`actionlint` 和离线敏感信息扫描。既有打包提示涉及可选时区数据和数据库驱动。

T-23 运行 `python scripts/browser-test.py --zip dist/v0.9.0/Yuban-Windows-x64.zip`。一次并行运行时窄屏用例在保存通用关键词的确认框处超时，完整源码回归和同一 ZIP 的独立复跑均通过，首次原因未确定。最终 ZIP 的 SHA-256 为 `c47893c182fed0319cc4631ed354d0ae0e5f99131407bc1575e8d1c3a484b75c`。

## 当前问题

Windows 本机 Chrome 已验证扫码、资料、未读提示和单会话的一次收发。工作台回显判断、真实多标签、持续在线、自动回复、真实交易、外部模型和容器部署仍有待验证的路径，详见[已知问题](issues.md)。

## 下一步

T-23 若继续实机联调，先只监听一个已确认的测试会话。再次实发前另获明确授权，核对工作台发送计数、官网和接收侧，再观察跨时段运行与网络恢复。若出现错配或中断，立即全部接管并断开。回退时先停服，另存新版数据，使用独立目录中的 v0.8.0 与升级前完整备份恢复。

T-22 由维护者跟进真实多标签收发和升级兼容性。出现会话错配、重复回复、启动失败或数据异常时，先全部接管、断开并停服，另存新版数据。使用独立目录的 v0.6.0 和升级前完整备份回退，核对期间的订单及交付记录后再恢复值守。

T-21 在双方同意的测试会话里先确认单标签只拟稿，再验证同账号不同标签是否同步收到新咨询。需另获真实发送授权后核对发送、回显和接管。若出现重复或遗漏，先全部接管并断开，回官网核对。回退时停服、另存数据，使用独立目录的 v0.7.0 和升级前私人备份。

T-20 后续如需发布，按发布流程单独核对目标提交、版本、安装包和校验文件。真实会话验证范围仍见 T-19。

T-19 仅在双方同意的测试会话中，先核实官网标题、气泡方向与发送按钮。再用新咨询验证只拟稿，取得发送授权后逐条验证单次发送、实际送达、自动回复和人工接管。未确认布局时保持手动流程。需要回退时先断开并停服，将新版数据另存，使用独立的 v0.6.0 和升级前私人备份恢复。

T-18 维护者跟踪登录窗口状态和升级兼容性。若出现误关联、无法启动或数据异常，应断开登录窗口和接入程序，停止服务，另存新版数据，再用独立目录中的 v0.5.0 和升级前完整备份恢复。重新启用交付前核对升级后的订单和分配记录。

T-17 后续在本人明确操作下验证真实档案关联、同一浏览器打开消息和多账号情形。扫码不改变平台权限，自动收发与交易仍需单独接入。若网页结构变化，先断开并使用手动流程。

T-16 维护者跟踪首次导航超时。若遇到启动、数据迁移或重复分配异常，应停止新版及接入程序，单独保留新版数据，在独立目录使用 v0.4.0 和升级前的完整私人备份恢复。重新启用交付前，逐笔核对升级后订单、回执和已分配库存。

T-15 在取得实际渠道与类目许可后，按接入协议逐一验证商品和买家绑定、原渠道收发、权威订单复查、送达回执和撤权。接入程序须有独立的交易核对与幂等保障。没有接入许可时仅试聊或人工回复。

T-13 先用个人助手验证实际咨询的拟稿与人工核对流程。只有获准店铺与类目具备接口权限后，再以自然订单核对规格标识、实付、运费、优惠、售后、授权续期和撤销。消息和写入能力需独立确认。继续评估新手上手情况、Docker 与持续运行。
