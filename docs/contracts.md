# 鱼伴开发接口约定

首版 M1–M7 为单实例模拟环境。所有写入只通过 FastAPI 后端。模型和通知需显式配置启用。前端在 web/，Python 后端在 fish/，测试在 tests/。空库使用 0001_sim 建表，未知数据库版本拒绝启动。恢复采用事务导入，失败回滚。健康检查 GET /api/health 提供版本和模拟环境标记。生产进程关闭了公开的接口文档，字段校验见对应模块的 Pydantic 定义。

## 通用

API 同源 /api 前缀，JSON，成功直接返回对象，错误 HTTP 4xx {"detail":"中文原因"}。所有 ID 为字符串，时间 ISO UTC 字符串，金额整数分。写操作使用 POST 和 X-Requested-With: fish，cookie 会话。GET /api/state 为仪表盘全量快照，对应以下数组（按时间倒序，布尔字段 0/1）。SSE GET /api/stream 在变更后 message 事件触发前端刷新。GET /api/auth 返回 {setup:boolean,authenticated:boolean}，setup 为 true 需设置密码。POST /api/setup、/api/login {password} 至少 10 位。POST /api/logout {}。本节和通用存储由主线程负责。

Python 模块均使用 from .db import tx, one, rows, uid, now, audit, problem, scrub。with tx() as db: 打开 sqlite3.Connection（row_factory=sqlite3.Row，写用 BEGIN IMMEDIATE，异常自动回滚），tx(False) 只读。one(db, sql, params=()) 返回 dict 或 None，rows 同签名返回 list[dict]。uid() 返回随机字符串，now() 返回 ISO。problem(msg, status=400) 直接抛 HTTPException。scrub(text) 脱敏。audit(db, shop_id, kind, detail, order_id='', level='info') 记录日志并生成通知待办，kind 中文，level 为 info/warn/critical，detail 为字符串。业务模块各自提供 SCHEMA (sqlite 建表字符串)，router (FastAPI APIRouter，无 /api 前缀)，snapshot(db) 返回 dict 合并入 state，由主线程统一注册、鉴权和调用。不要在写事务内调用其他 tx 或网络。日志 audit 数组字段 id,shop_id,kind,detail,order_id,level,created_at。GET /api/audit?shop_id=&q=&level=&kind=&start=&end=&page=1 返回 {items,total} 每页 50；/api/audit/exports 同参数 GET CSV。

## 本地辅助客服与暂停保护（v0.2.0）

独立的 `assist.db` 由 `fish/assist.py` 初始化。以下路径均以 `/api/assist` 为前缀，需管理员会话，写入和预演使用既有同源请求头。辅助档案不进入模拟快照、JSON 备份或重置。金额用整数分，咨询不持久化。所有渠道的真实执行能力恒为关闭。

| 路径 | 请求与约束 |
| --- | --- |
| GET 根路径 | 返回 `accounts, products, capabilities, paused, live_enabled`。每项能力含 `key,label,reason,enabled`。人工记录不影响 enabled。 |
| POST /accounts | `name,channel,checks,scope,edition,reference,expires`，编辑带 id、version。channel 为 local、official 或 partner。核验状态为 pending、requested、unavailable 或 documented。材料仅填摘要、文档版本和自编代号。日期 YYYY-MM-DD 按北京时间计算，可留空。 |
| POST /accounts/{id}/risk、/accounts/{id}/remove | 前者带 version 和 blocked，后者带 version。删除档案级联删除该档案的规格。 |
| POST /products、/products/{id}/remove | 保存用 `account_id,delivery,name,variant,price,floor,shipping,stock,faq`，编辑带 id、version。floor 为单件底价，null 时禁止让价。shipping 整单收一次。删除带 account_id 和 version。 |
| POST /draft、/rehearse | `account_id,product_id,version,qty`，version 为商品版本，qty 为 1 至 100。草稿另带 text，返回 intent、reply、reason、handoff、total。预演按标价返回 steps、reply、total、blocked、reason。均只读，无模型、通知、支付或交付。 |
| POST /pause | `{paused:boolean}`。持久化全局暂停并取消待发，正在外发的通知标记 unknown，取消在途模型回应，禁用模型和渠道。恢复不重放。 |

过期、暂停与版本冲突返回 409，商品不属于指定店铺返回 404。GET /api/state 增加 paused、serial 和 live_enabled。GET /api/health 保留 simulation=true 并标注 live_enabled=false。暂停与模拟备份恢复后的冻结分别生效。

## 个人卖家与备份（v0.4.0）

- `POST /api/assist/draft` 可带已发摘要 sent，含 account_id、account_version、product_id、version、qty、topic、total（含运费总价，单位分，可空）。按规格、店铺、数量、版本及报价范围复核。摘要不包含买家身份，不确认成交。
- `GET /api/assist/vault` 需要管理员会话与 X-Requested-With。仅返回别名、商品规格模板、格式和时间，浏览器将其加密为 .yuban 文件。`POST /api/assist/vault` 接收解密后的 snapshot、prefix 和 confirm=copy，限制 2 MiB。创建新的暂停档案，冲突时整批取消。模拟交易继续使用独立的 /backup 与 /restore，详见[迁移说明](vault.md)。

## 单店只读核对（v0.3.0 至 v0.4.0）

所有路径以 `/api/readonly` 为前缀。沿用本地管理员会话和写请求头。只在管理商品关联时写入本机辅助库的 listing_links 表。核对结果不写入交易数据、模拟日志或外发队列。既有 `simulation` 和 `live_enabled` 仍表示模拟与真实执行开关。只读状态从独立端点读取，不允许凭借手工核验记录启用渠道。

| 路径 | 契约 |
| --- | --- |
| GET /{account_id} | 只取本机 configured、ready、connected、reasons、checked_at、expires、personal、can_identify。时间为 Unix 秒，无连接为 0。 |
| POST /identify、/bind | 限本机单店向导。两者均需 account_id、account_version、confirm=true 和有效许可记录。识别返回脱敏昵称、授权编号尾号、截止时间与最长 120 秒的 ticket。绑定时带上 ticket，复核同一会话、档案、店铺身份和授权，连接不超过 900 秒。 |
| GET /{account_id}/mappings | 仅返回本店已确认的规格关联。 |
| POST /mapping、/mapping/remove | 档案字段、product_id、version 和 mapping_version，首次为 0。保存需要 provider_item，可选成对提供 provider_product 和 provider_sku，均为数字字符串。规格编辑后重新确认。 |
| POST /connect | account_id、account_version。需要档案渠道 partner、三项材料、范围、代号、有效期和服务端单店配置。向闲管家校验唯一授权店铺、身份和截止时间，连接最长 900 秒。 |
| POST /disconnect | 同上两个档案字段。只撤销本机连接，允许暂停或冻结时断开。 |
| POST /compare | 两个档案字段、product_id、version、qty、expected、paid、payment、refund、refunded。商品和版本来自本地，金额为分。payment 取 unknown、unpaid、paid、closed，refund 取 unknown、none、pending、done。无外发。 |
| POST /lookup | 两个档案字段、本地 product_id 和 version，另需 order_no、provider_product、provider_item、provider_sku 四个数字字符串。每次按单查详情，前后核验店铺。仅 order_no 进入详情请求正文。商品、闲鱼条目和渠道 SKU 必须分别与响应一致。 |

手工调整时提交 agreed_price、discount、freight（单位分）与 confirmed=true。按单价乘数量减整单优惠再加实收运费核对应付。已关联时 /lookup 还需 mapping_version 和匹配的编号。两个核对接口返回 source、matched、qty、baseline、expected、paid、refunded、payment、refund、issues、pricing 和 checked_at。matched 只说明金额及状态检查未见差异。任一核对结果均不可作为发货授权。缺少权限、标识冲突、过期或暂停时拒绝查询。服务商返回异常时使用固定错误提示并清除连接。重启、退出登录或紧急暂停后重新核验。

唯一的可选提供方是[闲管家自研 ERP](https://share.apifox.cn/3ac13d69-5a38-4536-ae9b-a54001854ef8/doc-8472075)，按其[接入说明](https://share.apifox.cn/3ac13d69-5a38-4536-ae9b-a54001854ef8/doc-2686716)使用固定 HTTPS 地址、[店铺授权查询](https://share.apifox.cn/3ac13d69-5a38-4536-ae9b-a54001854ef8/api-93586388)与[订单详情](https://share.apifox.cn/3ac13d69-5a38-4536-ae9b-a54001854ef8/api-93586385)。无批量订单、聊天或写入接口。配置和限制见[使用说明](assist-guide.md)。真实店铺、授权续期和撤销仍待联调。

## 交易服务 fish/trade.py

负责多店、SKU、库存、模拟订单和五类履约。主线程提供以下基础表（字段全部 NOT NULL，仅 id 主键，数值为 INTEGER，其余为 TEXT），交易模块负责其余表与初始化样例 seed(db)，样例店 shop-a、shop-b。交易模块提供 recover(db) 用于启动核对任务。

- shops(id,name,enabled)
- skus(id,shop_id,product,name,price,floor,strategy,steps,rounds,ttl,discount,bulk_qty,bulk_off,free_shipping,approval,delivery,content,pool_id,script,version)。product 商品名，name 规格名，strategy fixed/steps/ai，steps 英文逗号分隔的分，rounds 最大让价次数，ttl 分钟，discount 最大优惠百分比整数，bulk_qty 达量、bulk_off 整单减分，free_shipping 0/1，approval auto/manual，delivery text/card/api/parcel/service。content 模拟发货内容，script 话术。pool_id 或空字符串。
- quotes(id,conversation_id,sku_id,sku_version,qty,price,expires_at,created_at) 为对话模块创建，price 为整单报价，过期或版本不对不使用。conversations(id,shop_id,sku_id,buyer,version,human,created_at)。
- 交易模块自建并返回 pools[{id,name,available,reserved,used}]，orders[{id,shop_id,sku_id,buyer,qty,amount,proposed,payment,delivery,status,reason,version,created_at,...}]。payment unpaid/paid/refunding/refunded/closed；status pending/approval/held/fulfilled/uncertain/service/shipped/completed；delivery 同上。proposed 为拟改价整单金额或 0。GET /orders/{id} 返回 {order,units:[{id,status,content}],...} 仅此处展示模拟交付内容。
- POST /shops {id?,name,enabled}，/skus 完整字段 id 可选，/pools {name}，/pools/{id}/stock {codes:string[]} 或 {qty:number}。创建均返回含 id 的对象。
- POST /sim/orders {sku_id,buyer,qty,quote_id?,request_id,requirements?} 返回订单。POST /sim/events {order_id,event_id,type,amount?,tracking?,carrier?} 的 type 为 pay/refund/close/ship/complete/timeout。timeout 模拟付款后发货回执丢失。先收到退款时暂停，不能推断已付款。request_id、event_id 各自全局唯一，跨店不得复用，相同 ID 必须对应相同参数。
- POST /orders/{id}/quote-approval {version,approve:boolean} 复核改价。POST /orders/{id}/review {version,action,reason?,sku_id?} 支持 pause/resume/confirm_delivered/check/refund/reject_refund/complete/change，返回订单。换规格时指定 sku_id。hold_for_buyer(db,shop_id,sku_id,buyer,reason) 用于对话模块暂停关联订单。
- 交易模块调用 fish.chat.validate_quote(db,quote_id,sku,buyer,qty) 返回整单分或抛出异常。API 模拟超时无真实网络。所有库存、交付原子化。

## 客服服务 fish/chat.py

负责报价、动态路由、真实模型配置、本地演练、接管。自建 conversations, quotes 字段如上及 messages(id,conversation_id,role,content,experts,created_at)，role buyer/assistant/human，experts 字符串；models[{id,name,base_url,model,shop_id,expert,enabled,key_env}]，usage[{id,shop_id,model,expert,input_tokens,output_tokens,created_at,...}]。snapshot 返回以上数组和 quotes、conversations。
- POST /sim/messages {shop_id,sku_id,buyer,text,qty:1,message_id} 返回 {conversation_id,reply,quote_id?,...}。/conversations/{id}/handoff {human:boolean}，/conversations/{id}/reply {text}。/models {id?,name,base_url,model,shop_id,expert,enabled,key_env}，/models/{id}/test {}。key_env 是 FISH_MODEL_ 开头的环境变量名称，空表示本地模型。禁用时走本地规则。模型仅按管理员配置访问，防止秘钥泄漏。与交易模块保持同一口径。

## 系统、通知与恢复

- state 含 notices[{id,shop_id,order_id,level,detail,count,resolved,created_at}], channels[{id,shop_id,kind,target_env,events,enabled}], frozen:boolean。POST /channels {id?,shop_id,kind,target_env,events,enabled} kind email/wecom/dingtalk/feishu/webhook，目标为 FISH_NOTIFY_ 开头的环境变量名，events 为逗号分隔 info,warn,critical。POST /notices/{id}/resolve {}。POST /channels/{id}/test {send:false} 预览，true 显式测试。
- GET /backup 下载备份，POST /restore 请求体为原始备份文件，POST /unfreeze {} 恢复自动处理。POST /reset {confirm:"RESET"} 重置演练数据。
- 备份使用 fish/1 格式。表中按列序保存行，排除 meta、alembic_version 和 outbox。恢复前保留上一份本地备份，合并历史交付摘要，禁用外部连接，待核对订单保持暂停。旧文件缺少 delivery_guard 时补空表。持有文件的人能读取全部模拟业务数据，管理员应保护其存储位置。
- 登录后 GET /api/stream 使用 SSE 发送变化序号，前端以 /api/state 重新加载已提交状态。连接断开时定时补查，重启后重新登录。/api/state 返回业务快照、最近 200 条日志和最多 500 条待办。日志独立分页，/api/audit/exports 使用 GET 下载筛选后的 CSV。模型用量的未知值为 null。
