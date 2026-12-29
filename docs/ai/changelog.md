# 重要变更

## [0.10.0](https://github.com/Treasoni/Xianyuautoagent/releases/tag/v0.10.0)

2026-12-29　T-24、T-25 · [Windows Release](https://github.com/Treasoni/Xianyuautoagent/actions/runs/52443507280) · [新客接待](../reception.md)和[授权订单](../fulfillment.md)

- 首次公开发布下方 v0.9.0 本地候选版中的未读发现和持续监听。下载 `Yuban-Windows-x64.zip` 并全部解压，保留同级运行库。已有用户请先停止旧版并备份整个数据目录。
- 个人卖家助手增加按规格设置的新客接待。显示等待数量与时长，最多同时使用三个标签，随时可转人工。原有手动流程继续保留。
- 适配官网实测的三行会话列表时间和聊天顶部商品卡片。忽略买家发来的链接和推荐卡片，商品来源无法确认时交给人工。
- 同一买家连续补充的文字可一起核对。按规格和件数重算含运费报价，支持单次澄清。收到买家插话后核对完整卖家气泡，不确定时停止该会话。
- 自动值守增加改价和交付审批。授权接入程序可以按单核对并获取一次性分件指令，支持文字、卡密、供应商接口、实物和服务五类。只扫码时仍需在闲鱼核单并处理交易。

## 0.9.0 本地候选版

2026-12-29　T-23 · [未读发现与持续监听](../live.md)

- 增加「新会话发现」。按官网标签和左侧位置标记新增、已有未读。确认打开后，有 120 秒核对商品并选择是否带入该买家的末条文字拟稿。
- 打开或查看官网消息标签时短暂显示绿色会话编号，帮助区分专用标签和日常浏览器。
- 增加可选持续监听、读取间隔、断线重试、滚动限频和冷却提示。临时中断撤销待发建议，恢复只拟稿或保留人工。未确认发送结果不会重发。
- 主动退出停止相应后台任务。管理员登录自然过期后，已确认的持续监听和未读发现可继续运行，重新登录可管理。仍需保持电脑和官网在线。
- 真实测试中验证了单会话接收、规则拟稿、人工确认发送与测试方手机收信。工作台曾未确认已送达的回复。改进了回显稳定性检查，真实复测仍待完成。

## [0.8.0](https://github.com/Treasoni/Xianyuautoagent/releases/tag/v0.8.0)

2026-12-28　T-21、T-22 · [构建与发布记录](https://github.com/Treasoni/Xianyuautoagent/actions/runs/52284581541) · [多会话实时客服](../live.md) · [档案通用关键词](../duty.md)

[Windows 64 位便携包](https://github.com/Treasoni/Xianyuautoagent/releases/download/v0.8.0/Yuban-Windows-x64.zip) · [SHA-256 校验文件](https://github.com/Treasoni/Xianyuautoagent/releases/download/v0.8.0/SHA256SUMS.txt)

从上个公开版 v0.6.0 升级时，请先停止旧版，备份完整数据目录，再在新目录解压。升级后各会话默认未监听。首次使用建议先选一个会话，仅拟稿，核对消息和报价。

- 一个个人账号可选中最多 3 位买家，各自独立拟稿、报价和接管。可一键接管当前档案全部会话，接管后可恢复仅拟稿。
- 增加 0 至 30 秒自动回复延迟。新消息到达会取消旧建议。面板显示咨询数、发送数、剩余时间和最近 30 条处理记录。
- 普通问题优先匹配规格关键词，未命中时再查档案通用词。更新通用词会停止旧监听并停用该档案外部自动回复，自动交付设置不变。
- 增加重复买家拦截及未选择聊天、历史加载中、输入控件缺失等提示。

## 0.7.0 本地候选版

2026-12-28　T-19 · [实时客服指南](../live.md)

- Windows 个人账号登录后可监听一个自己选中的官网文字会话。新消息显示在工作台，默认只拟稿。支持确认发送、单独开启自动回复、人工接管和停止监听。
- 复用规格值守规则与阶梯议价。可选本机模型结合最近 8 条上下文从已配置话术和公开说明中选答。风险咨询转人工，型号和尺码等数字不直接触发降价。
- 发送前重新核对本人资料、会话和待回复消息。切换买家或回显不明时停发，不自动重试。重复打开同一消息页会将其置前，保留已有草稿。

## [0.6.0](https://github.com/Treasoni/Xianyuautoagent/releases/tag/v0.6.0)

2026-12-28　T-17、T-18 · [构建与发布记录](https://github.com/Treasoni/Xianyuautoagent/actions/runs/52255022031)

[Windows 64 位便携包](https://github.com/Treasoni/Xianyuautoagent/releases/download/v0.6.0/Yuban-Windows-x64.zip) · [SHA-256 校验文件](https://github.com/Treasoni/Xianyuautoagent/releases/download/v0.6.0/SHA256SUMS.txt) · [扫码登录与换号指南](../login.md)

- 在「个人卖家助手」选择本地档案后可直接扫码，无需创建商品或导入日常浏览器登录资料。
- 支持核对本人资料、确认关联、打开官网消息、断开和解除关联。各档案的浏览器会话隔离，专用窗口关闭后需重新扫码。
- 消息由本人手动处理。扫码不会启用自动回复、平台改价或发货。
- 恢复模拟备份时可等待短暂的后台任务完成。等待期间如有新数据写入，工作台将停止恢复并提示重新核对。

## [0.5.0](https://github.com/Treasoni/Xianyuautoagent/releases/tag/v0.5.0)

2026-12-27　T-15、T-16 · [构建与发布记录](https://github.com/Treasoni/Xianyuautoagent/actions/runs/52087659856)

[Windows 64 位便携包](https://github.com/Treasoni/Xianyuautoagent/releases/download/v0.5.0/Yuban-Windows-x64.zip) · [SHA-256 校验文件](https://github.com/Treasoni/Xianyuautoagent/releases/download/v0.5.0/SHA256SUMS.txt) · [自动值守与接入说明](../duty.md)

- 在辅助客服中可按规格保存关键词、静默规则、兜底回复及每轮让价，连续试聊可核对含运费报价。可选本机模型匹配已有话术。
- 新增独立的同机消息与交付协议，支持人工接管、回执确认、固定内容和逐份卡密分配。紧急暂停关闭开关，已分配卡密不会因回执失败再次入库。
- 接入默认关闭。未内置真实闲鱼私聊和订单操作渠道。旧个人助手及模拟交易仍独立使用。

## [0.4.0](https://github.com/Treasoni/Xianyuautoagent/releases/tag/v0.4.0)

2026-12-27　T-13、T-14 · 个人卖家助手与加密备份 · [构建与发布记录](https://github.com/Treasoni/Xianyuautoagent/actions/runs/52081609438)

[Windows 64 位便携包](https://github.com/Treasoni/Xianyuautoagent/releases/download/v0.4.0/Yuban-Windows-x64.zip) · [SHA-256 校验文件](https://github.com/Treasoni/Xianyuautoagent/releases/download/v0.4.0/SHA256SUMS.txt) · [个人卖家上手](../personal-seller.md)

- 个人卖家可以打开闲鱼消息页，在工作台带入一条咨询，人工确认已发报价后继续会话，随时接管或结束。
- 支持本地商品链接关联、粘贴金额片段、按议价与运费核对。已有指定授权的卖家可使用单店识别向导。没有自动读写私信、改价和交付。
- 增加两类加密备份。辅助档案恢复为新的暂停副本，模拟数据维持独立恢复和冻结保护。

### 一并发布的 v0.3.0 候选版功能（T-11）

- 增加「只读核对」。按本地规格比较含运费标价、应付、实付及售后退款，显示多付或少付差额。手动核对无需订单号。
- 可选闲管家单店逐笔查询默认关闭。需要独立应用、授权记录与服务商核验。禁止批量读取、自动发信、改价和发货。真实联调待授权。

## [0.2.0](https://github.com/Treasoni/Xianyuautoagent/releases/tag/v0.2.0)

2026-12-27　T-09、T-10 · 本地辅助客服与模拟交易

[Windows 64 位便携包](https://github.com/Treasoni/Xianyuautoagent/releases/download/v0.2.0/Yuban-Windows-x64.zip) · [SHA-256 校验文件](https://github.com/Treasoni/Xianyuautoagent/releases/download/v0.2.0/SHA256SUMS.txt) · [构建与发布记录](https://github.com/Treasoni/Xianyuautoagent/actions/runs/52071528097)

- 首页增加「仅生成建议」「连接真实店铺」入口，保留原有模拟交易。接入页只记录八项权限的核实进度，平台操作全部关闭。
- 支持按本地店铺和规格生成草稿、核算价格与运费、预演五类交付。付款、售后或风险问题提示人工处理。
- 增加有效期提醒、单店暂停和全局紧急暂停。模拟备份和重置不会改写辅助档案，迁移时需停服保存整个数据目录。详见[辅助客服入门](../assist-guide.md)。

## [0.1.0](https://github.com/Treasoni/Xianyuautoagent/releases/tag/v0.1.0)

2026-12-27　T-07 发布 [Windows 64 位便携包](https://github.com/Treasoni/Xianyuautoagent/releases/download/v0.1.0/Yuban-Windows-x64.zip)及[校验文件](https://github.com/Treasoni/Xianyuautoagent/releases/download/v0.1.0/SHA256SUMS.txt)。下载后完整解压，保留 `_internal` 并双击 `Yuban.exe`。

2026-12-27　T-06 通过 GitHub Actions 构建 Windows x64 便携包，验证实际程序后发布到 Releases。README 与使用手册增加下载入口和解压步骤。

2026-12-26　T-04 增加 20 节图文使用手册。首次使用可按第 01–05 节核对首笔模拟交易和库存记录。

2026-12-26　T-02 增加鱼伴 0.1.0 本地模拟工作台、双店样例、动态专家与报价、库存池、五类履约、售后、通知与日志、备份恢复。新增 Windows 便携包构建、Docker Compose 和自动化验收。真实闲鱼接入未启用。

2026-12-26 接入 Codex 和 Claude Code 共享配置，添加首次同步说明和本地敏感文件忽略规则。
