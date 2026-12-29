# 项目架构

## 技术栈

运行时为 Python 3.14、FastAPI、Uvicorn、SQLite。SQLAlchemy 管理连接，Alembic 记录初始化版本。前端使用 Vue 3、TypeScript、Element Plus、Vite，Node.js 24 构建。Windows 采用 PyInstaller 目录包，Docker 采用多阶段构建。协作工具依赖 Git 和 Python 3.10+，Rulesync 版本由 `.ai/rulesync.lock.json` 固定。

## 目录与模块

`fish/reception.py` 给单次登录绑定接待配置、未读基线、等待队列和授权版本。最多使用三个网页会话，退出、档案或配置失效时撤销接待。`fish/live_page.py` 核对可见未读、会话归属、商品信息和发送气泡。`fish/live_experts.py` 匹配规格与数量，组合本地问答、价格规则和交付说明。`web/src/ReceptionPanel.vue` 提供配置和状态。

`fish/fulfillment.py` 按账号处理授权渠道的商品目录、订单快照、审批、改价和分件回执。`fish/duty_stock.py` 协调库存和卡密占用。`web/src/FulfillmentPanel.vue` 仅展示脱敏待办和处理结果。交易接入程序负责平台实查、实际执行和查证，网页会话不能调用交易接口。

`fish/discovery.py` 在连接窗口的资料核对循环内采样官方消息页。每个档案维护独立的内存清单，最多 60 个未读项。界面只接收随机选择编号、位置、时间、标签和未读数。选取操作复核档案、授权、来源、目标与未读状态，120 秒内允许带入同一会话的末条买家文字拟稿。关闭发现即撤销未使用的选择。

`fish/personal.py` 将本机管理员的 12 小时访问权与明确开启的持续工作分开。主动退出先撤销受影响的监听，再并行关闭浏览器。资料检查失败时只允许有限重试。长时会话按 30 分钟滚动计数，保留 512 条去重标记及 30 条界面消息。

每个登录窗口最多管理 3 个官网消息页。对应的 `fish/live.py` 监听任务分别持有消息游标、延时截止点、发送记录和操作版本。`web/src/LiveInbox.vue` 与 `web/src/live.ts` 通过仅限本机管理员的 `/api/live/` 按 slot 查看和切换会话，缺省为 1。只返回选中会话的消息、操作令牌和处理记录，其他会话仅返回状态摘要。登录资料复验串行处理，档案内全部接管会撤销旧操作。

`fish/duty.py` 在辅助库增加 `duty_shared`，按档案、档案版本和规则修订号读取通用关键词。试聊、网页监听和外部接入均由服务端装配规则。通用关键词不进入本机模型候选列表。修改通用库后，旧规则快照失效，外部自动回复需重新核对启用。

`fish/live_page.py` 在官网消息标签中核对账号入口、选中会话、聊天标题、网页节点及最后一条消息。历史节点仅标记起点。新文字先由 `fish/live_reply.py` 检查风险、查询当前规格的值守规则和短期上下文，按需交给本机模型选答。发送前复核本人资料和最新消息。新增我方气泡匹配才推进报价，回显不明停发。监听状态与外部值守接入、模拟交易各自独立。

`launcher.py` 在仅监听本机回环地址时启用桌面登录。`fish/personal.py` 管理档案、管理员会话和独立窗口生命周期。`fish/personal_browser.py` 使用 Playwright 驱动系统 Chrome 或 Edge。浏览器使用临时上下文，官网窗口展示二维码，辅助库的 `personal_key` 和 `personal_bindings` 保存本机密钥与带密钥的资料摘要。断开后不保留可登录的浏览器会话。

`web/src/PersonalLogin.vue` 和 `web/src/personal.ts` 只在本地档案下显示登录状态，使用 `/api/personal/` 路由。UI 轮询不会重复提交登录或关联请求。确认关联和打开官网消息时重新加载本人资料核验。登录模块不读取私信，不调用值守和交易接口。打包前后核查 Playwright 驱动文件与已安装发行包的记录和摘要。

`web/src/DutyPanel.vue` 和 `fish/duty.py` 负责规则、试聊、会话接管及本机 HTTP 接入。管理接口沿用管理员会话，`/api/bridge/` 限回环地址及独立的分角色凭据。规则与会话摘要增量存入 `assist.db`。消息正文不入库。规则和接管状态在可选本机推理前后复核。接入协议见[值守说明](../duty.md)。

`fish/duty_rules.py` 确定回复和报价，`fish/duty_match.py` 只接受本机模型返回的关键词编号。`fish/duty_stock.py` 在单一事务中核对已分配数量、去重和分配。接入程序负责真实送达及回执。模拟库存、手工核对和已授权的只读查询不触发分配。

个人账号操作由卖家主动完成。`PersonalBridge.vue` 接受单条咨询或自选商品链接，`Assistant.vue` 只在页内保留已发摘要。`ShopWizard.vue` 通过 `fish/readonly.py` 完成服务商店铺识别与确认。可选的应用信息由本机终端输入。商品关联写入 `assist.db` 的 `listing_links`，保留旧表版本。`fish/vault.py` 导入导出辅助模板，`web/src/vault.ts` 在浏览器加解密。

`.ai/` 保存规则、技能和工作流，Rulesync 根据 `rulesync.jsonc` 生成各客户端配置。`docs/ai/` 保存可共享的任务和交接信息，`.learnings/` 仅保存在本地。

- `launcher.py` 和 `fish/main.py` 负责单实例锁、服务生命周期、同源静态站点、鉴权、SSE、日志与定时任务。浏览器断线后补查快照，重启后重新登录。
- `fish/db.py` 定义基础表、事务和日志。订单处理与库存分配使用同一短写事务。外部请求在事务外完成。数据目录仅支持单机单实例。
- `fish/assist.py` 使用同一数据目录下独立的 `assist.db` 管理店铺、核验进度和辅助规格。前端 `AssistWorkspace.vue` 与 `Assistant.vue` 通过已鉴权的 `/api/assist` 接口读写，编辑和预演验证版本号。`fish/advice.py` 只生成本地建议，不进入模拟会话和交易系统。
- `fish/safety.py` 持久化全局暂停、取消排队任务、隔离在途任务并停用模型和通知。单店暂停、材料过期、恢复冻结与全局暂停独立生效。
- `fish/readonly.py` 提供手动订单核对和进程内只读连接，`fish/xgj.py` 仅允许闲管家授权列表与单笔订单详情查询。 `ReadonlyPanel.vue` 分隔手工和授权流程。档案、版本、暂停和渠道授权需在网络请求前后核实，原始订单不进入交易库或模型。
- `fish/chat*.py` 隔离会话，按意图选取专家，统一验证建议与议价。会话、商品和模型绑定变化时取消旧回复。
- `fish/trade.py` 保存模拟订单快照，处理审批、支付、退款、核销、回执和库存。可重复执行的事件有唯一请求标识。模拟API、物流和卡密均不接外部交易平台。
- `fish/identity.py` 管理管理员口令验证与会话。`fish/notify.py` 发送管理员启用的通知。`fish/archive.py` 导出一致性快照，恢复时关闭外发并隔离可疑库存。
- `web/src/` 分工作台、模拟、会话、订单、库存、模型与通知、日志和系统设置。接口字段见[开发接口](../contracts.md)。

## 扩展与验证

运行 `py -3 .ai/agent.py check` 验证协作配置。安装项目虚拟环境与前端依赖后，`py -3 .ai/agent.py verify` 执行后端回归、前端测试、类型检查与构建、打包静态检查、浏览器回归。独立容器、长时和安装包验证见[操作手册](../../README.md)。公共配置维护见[同步指南](../../.ai/guides/sync.md)。
