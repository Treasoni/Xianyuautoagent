# 鱼伴 · 本地辅助客服与模拟交易

源码版本 **0.8.0**。在 Windows 本机打开「辅助客服 → 个人卖家助手」，选中本地档案，点「扫码登录」。用手机闲鱼 App 在专用浏览器的官网窗口扫码，核对本人资料后确认关联。详见[扫码登录、换号与断开](docs/login.md)。

**个人账号实时客服（试用）**　同一账号可分别打开 3 个官网消息标签，手动选中不同买家，再为各自的规格开启「监听并拟稿」。自动回复需逐个会话确认，可设置 0 至 30 秒延迟。切换会话不停止其他会话的自动发送。请先读[实时客服上手与停发](docs/live.md)。

「自动值守」支持档案通用关键词。普通问题先查商品规格，再查本档案的通用规则。工作台可查看每个会话的处理记录、单独接管或一次接管整个档案。真实多标签收发与送达仍需在获准的测试会话中验证。

独立窗口不会导入日常浏览器的 Cookie。扫码不会开通自动改价或发货权限。可按规格设置关键词、试聊和连续议价。单独启用的同机接入接口可返回话术、固定交付内容和卡密，依赖另行获准的接入程序。可选的闲管家单店查询只读，尚未实店联调。详见[值守试聊和接入协议](docs/duty.md)。

[个人卖家上手与开源调研](docs/personal-seller.md) · [规格关联和议价核对](docs/reconcile.md) · [加密备份](docs/vault.md)

**第一次体验新版**　按[使用说明](docs/assist-guide.md)完成建档、报价、预演和订单核对。GitHub 最新发布版可能早于当前源码。请在「系统设置」核对版本，v0.1.0 仅支持模拟交易，v0.2.0 尚无只读核对页。

**[下载 Windows 64 位便携包](https://github.com/Treasoni/Xianyuautoagent/releases/latest/download/Yuban-Windows-x64.zip)** · [查看所有版本](https://github.com/Treasoni/Xianyuautoagent/releases)

在 Releases 的 **Assets** 里选择 `Yuban-Windows-x64.zip`。仓库的 **Code → Download ZIP** 和版本页的 **Source code** 都只含源码，里面没有 `Yuban.exe`。

**想练习模拟订单？** 打开 [v0.1.0 图文使用手册](docs/user-guide.md)，按第 01–05 节完成第一笔模拟月卡交易，再按需练习多店库存、人工接管和退款。截图中的账号、订单和卡密均为演练数据，新版入口位置有所调整。

需要离线阅读时，下载[离线网页版](docs/Yuban-Guide.html)并用浏览器打开，或使用 [PDF 打印版](output/pdf/Yuban-Guide.pdf)。

## Windows 首次使用

1. 右键 `Yuban-Windows-x64.zip`，选择「全部解压」。进入 `Yuban` 文件夹，保留与程序同级的 `_internal` 文件夹。双击 `Yuban.exe`，浏览器会打开 [本机工作台](http://127.0.0.1:8765)。若没有弹出，手动打开此地址。程序未签名，可在下载目录用 PowerShell 运行 `Get-FileHash .\Yuban-Windows-x64.zip -Algorithm SHA256`，与同版 `SHA256SUMS.txt` 核对。
2. 设置至少 10 个字符的管理员密码并妥善保存。使用专门的本地密码，无需输入闲鱼信息。关闭网页后服务仍运行，在启动窗口按 Ctrl+C 停止。重新启动后需要登录。
3. 首页点「个人卖家助手」可试用本地客服。「只读核对」可比较含运费标价、应付、实付和退款。「店铺接入」管理渠道核验清单。若要练习订单，点击「开始模拟交易」，选「小鱼数字铺 / 设计素材会员 · 月卡」，数量 1，输入「请问怎么发货，能便宜一点吗？」。初始标价 29 元，首次阶梯报价 28 元。勾选使用报价，依次点击「模拟下单」「模拟付款」。
4. 查看模拟卡密，连续点击两次「重放付款通知」。同一单应只有一份核销记录。切到年卡重试，可体验人工审批。进入「订单管理」可继续处理已有订单。

首次启动前请只在本人控制的电脑上运行。默认服务仅监听本机。管理员会话有效期 12 小时。数据默认保存在 `%LOCALAPPDATA%\Yuban`，同一数据目录只允许运行一个服务。端口冲突时可在程序目录运行 `.\Yuban.exe --port 8877`。

## 练习商品与订单

| 入口 | 可以做的事 |
| --- | --- |
| 我的店铺、商品与规格 | 新建模拟账号，添加同款规格，分别配置标价、底价、固定价或阶梯或智能议价、最大让价比例、报价期限、轮次、满减、包邮、审批、话术与交付方式。页面金额单位为元。 |
| 库存管理 | 新建库存池、生成测试库存或逐行导入合成卡密。多个规格绑定同一池即共享，独立库存单独建池。两店月卡默认共享 8 份，年卡独立 3 份。可用库存降到 2 件及以下会提醒关联店铺。整单缺货时先等待，补货后再检查能否交付。 |
| 会话中心 | 按店铺、买家和规格隔离历史。简单问题由单个专家回答，复合问题合并回复。接管可阻止迟到回复。恢复对话不会解开已暂停的订单。 |
| 模拟交易、订单管理 | 买家口头声称付款不会触发交付。仅模拟付款事件可推进订单。换规格、退款、发货回执不明时，按订单提示复核。核对无误才补记已送达，不能盲目重发。 |
| 通知与待办、日志中心 | 站内待办默认启用。同一未解决异常聚合计数，归档不改变订单状态。可按店铺、订单编号、时间、类别、等级筛选记录，导出脱敏 CSV，查看模型用量。时间按本地显示，日期筛选按 UTC。 |

| 样例商品 | 如何验证交付 |
| --- | --- |
| 摄影入门讲义 | 付款后查看固定资料。 |
| 设计素材会员 | 按份核销测试卡密。月卡自动改价，年卡需审批。 |
| 云端渲染 | 查看模拟供货凭证。另下一单选择「付款并模拟回执超时」，核对前保持锁定。 |
| 手账本 | 付款预留库存后「模拟寄件」，可填写虚构物流信息，再模拟确认收货。 |
| 头像定制 | 填写服务需求，付款后转为人工服务单，填写完成说明后完结。 |

## 选配模型与外发通知

默认没有外部调用。只用虚构的买家、商品、卡密和地址进行测试。启用外部模型后，商品名称、说明、标价、数量和最近的脱敏消息可能发给所选模型并产生费用。不要在话术或会话里输入真实隐私信息。通知发送模拟事件等级和店铺、订单尾号。

- 模型和通知仅从环境变量取值，不会自动加载源码根目录的 `.env`。使用操作系统私有环境或容器的私有 `env_file` 注入值，重启程序。在页面中只填变量名。不要把实际密钥、Webhook 地址写入配置名称、URL 路径或仓库。
- 「模型配置」使用支持 OpenAI Chat Completions 的文本接口。填写模型 ID 和根地址，服务追加 `/chat/completions`。本机 Ollama 可试 `http://127.0.0.1:11434/v1`，需预先运行兼容模型，密钥可空。容器中的回环地址仅指该容器。远程服务如 OpenAI、DeepSeek 或通义兼容接口需公网 HTTPS 地址与 `FISH_MODEL_PRIMARY` 等变量。优先选择指定专家，其次同类配置优先本店。禁用全部模型可回到规则模式。
- 「通知与待办」支持企业微信、钉钉、飞书、自定义 HTTPS Webhook 和 SMTP SSL 邮件。变量名如 `FISH_NOTIFY_MAIN`，值为服务商完整机器人地址，或邮件 JSON 对象。邮件变量需包含 `host`、`from`、`to`、`password`，可选 `user` 和 `port`（默认 465）。仅支持直接接受文本的机器人。预览不外发，启用后匹配事件会真实发送。网络连接失败最多尝试三次，接收结果不明时停止自动重试。

## Docker 单机部署

需要完整源码、Linux 容器引擎和 Compose v2。构建需要拉取基础镜像和依赖。默认绑定服务器回环地址，使用服务器本地浏览器或 SSH 端口转发访问，避免直接暴露管理端口。首次启动先设置管理员密码。

```sh
docker compose up -d --build
docker compose ps
docker compose logs --tail=50 yuban
docker compose stop
docker compose start
```

健康检查地址为 `http://127.0.0.1:8765/api/health`。命名卷 `fish_store` 挂载到 `/var/lib/yuban`。重建时保持 Compose 项目名不变。不要用 `down -v` 删除业务卷。服务器持续运行依赖主机可用性和电源管理。Windows 版关闭终端或休眠时不会继续值守。

## 备份、升级与回退

「系统设置 → 加密备份」可分别导出模拟数据和辅助档案，恢复辅助档案时需重建授权记录和商品关联。 模拟环境的 JSON、重置与恢复均不包含本地档案、辅助商品或全局暂停状态。升级和迁移前停服并复制整个数据目录，包含明文的 `assist.db`。如果旧版仍在运行，请先在其启动窗口按 Ctrl+C。直接双击新版可能重新打开旧工作台。

1. 暂停变更并核对待办，在「系统设置」下载 JSON，记下当前版本。**此 JSON 是明文**，含会话、库存和模拟卡密，不含管理员密码、环境变量值或待发队列。只保存在受保护的私人目录，勿上传。导入与导出限制为 64 MiB。超过限制时停服后完整复制数据目录。
2. 升级前保留旧版目录或镜像。Windows 停服后另存整个数据目录，解压新版至新位置。Docker 停止服务后保存卷快照，再用同一项目名重建。不要让两版同时操作同一数据目录。
3. 迁移时在新环境设置管理员密码，选择本人导出的备份，核对时间和订单数再恢复。校验和用于发现意外损坏，无法证明文件来源。恢复前的自动副本位于数据目录的 `before-restore.json`，下一次导入可能覆盖它。
4. 恢复后系统冻结，原外发和模型配置停用，历史任务不自动重放。对照订单、已用卡密、回执和待办，尤其检查快照之后可能发出的货。新机器无法获知未写进备份的交付。确认后恢复运行，逐单处理暂停，按需重新启用连接。
5. 若启动失败或数据不符，停止新版本，在独立目录或新的本地卷中用旧版及升级前的完整快照启动，核对健康检查与订单后再切回。未知数据库版本会拒绝启动。重置演练会清除模拟店铺、交易、会话、库存和模型通知配置，保留管理员密码，操作前另存备份。

## 源码与测试

开发环境使用 Python 3.14、Node.js 24、npm 和 Git。浏览器回归需要 Chrome 或 Edge，也可在虚拟环境执行 `python -m playwright install chromium` 安装测试浏览器。Windows 源码启动示例如下。

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
npm.cmd --prefix web ci
npm.cmd --prefix web run build
.\.venv\Scripts\python.exe launcher.py
```

源码默认数据目录为 `data/`，可在启动前设置 `FISH_DATA` 指向本机独立目录。前端开发服务器通过 8765 端口代理后台。接口和模块见 [开发接口](docs/contracts.md)。下面的测试会建立独立的临时数据库。

```powershell
.\.venv\Scripts\python.exe -m pytest -q
npm.cmd --prefix web test
.\.venv\Scripts\python.exe scripts/browser-test.py
.\.venv\Scripts\python.exe scripts/soak.py --hours 24
.\.venv\Scripts\python.exe scripts/docker-smoke.py
.\scripts\package.ps1
.\.venv\Scripts\python.exe scripts/browser-test.py --zip dist/Yuban-Windows-x64.zip
```

## 发布 Windows 便携版

本地并排构建不同版本时可执行 `.\scripts\package.ps1 -Versioned`，输出到 `dist/v版本号/`。不带参数时沿用 GitHub Actions 的 `dist/` 输出位置。

普通提交不会发版。每次确定要发布新版本时，先在 `fish/__init__.py` 更新 `__version__`，再执行 `npm.cmd --prefix web version 0.2.1 --no-git-tag-version` 同步前端版本。把示例中的 `0.2.1` 换成实际新版本，更新说明并将改动提交、推送到 `main`。

以下两种方式任选一种。

- **在 GitHub 操作**　打开 [Actions → Windows Release](https://github.com/Treasoni/Xianyuautoagent/actions/workflows/windows-release.yml)，选择 **Run workflow → main → Run workflow**。流程从代码读取版本，验证通过后创建对应标签并发布。
- **在本地推送标签**　确认当前提交已在远端 `main`，运行 `git tag v0.2.1`，再运行 `git push origin refs/tags/v0.2.1`。标签必须与代码版本一致。

流程会在 Windows x64 上跑测试、构建前端、打包，再解压 ZIP 并启动其中的程序完成浏览器交易测试。全部通过后发布便携包和 SHA-256 校验文件。仓库需允许 GitHub Actions 运行并授予发布任务写入仓库内容的权限，无需另存个人令牌。

发布失败时查看 Actions 中失败的步骤。临时网络问题可重跑原任务。若已创建发布草稿，先检查草稿及附件。需要改代码时使用新版本号，保留已有标签和发布记录。回退时按「备份、升级与回退」一节恢复旧版本与对应快照。

## 协作环境（仅完整 Git 仓库）

需要 Git 和 Python 3.10 或更高版本。克隆后在仓库根目录运行以下命令，再重新加载客户端。

```powershell
py -3 .ai/agent.py sync
py -3 .ai/agent.py check
```

macOS 和 Linux 可将 `py -3` 换成 `python3`。首次同步会按需下载并校验锁定版本的 Rulesync。只在信任项目代码时启用 Hook。

## 配置与隐私

- 修改共享规则和技能请编辑 `.ai/`，按[同步指南](.ai/guides/sync.md)重新生成客户端配置。
- 本项目无需闲鱼登录信息。保留私人配置和数据于 Git 之外，示例文件仅使用占位符。
- 共享[任务表](docs/ai/tasks.md)和[进度](docs/ai/progress.md)中不要记录个人信息。提交前用 `git diff --cached` 检查内容。

协作配置来自 [Agent Template Kits](https://github.com/Treasoni/Agent-Template-Kits/tree/df8a024d9360f719f7a75d925e684ca89ac8e38f)，见[模板许可](.ai/LICENSE.txt)。
