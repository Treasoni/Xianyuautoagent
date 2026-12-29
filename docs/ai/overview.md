# 项目概览

## 用途

[v0.10.0 Windows 便携版](https://github.com/Treasoni/Xianyuautoagent/releases/tag/v0.10.0) 支持按账号开启[新客接待](../reception.md)。可以按规格选择人工、仅拟稿或自动回复，默认手动。网页需能核实新增未读、商品和会话，无法确认时转人工。[订单核对和分件交付](../fulfillment.md)需要另行授权的本机接入程序。个人扫码本身不能自动改价或发货。

v0.9.0 本地候选版在 Windows 上支持[官网未读发现与持续监听](../live.md)。打开未读前由本人确认，匹配商品后可带入末条咨询。默认限时、仅拟稿。可为单个会话启用持续监听，显示读取、重试和冷却状态。实际可用性取决于官网登录和推送，无法保证连续在线。

[v0.8.0](https://github.com/Treasoni/Xianyuautoagent/releases/tag/v0.8.0) 便携版支持同一账号最多 3 个独立的[官网文字会话](../live.md)。每个会话单独确认规格、数量和自动回复延迟，可逐个接管或一次接管当前档案。新增档案通用关键词和不含消息正文的处理记录。真实多标签推送与收发还需验证。

v0.7.0 本地候选版新增[个人账号实时客服](../live.md)。Windows 专用窗口可为本人选定的单个普通文字会话监听新咨询、拟稿、经确认发送或启用自动回复。上下文只在内存中保留，人工接管后仍可查看新消息。实机收发验证范围见[已知问题](issues.md)。

[v0.6.0 Windows 便携版](https://github.com/Treasoni/Xianyuautoagent/releases/tag/v0.6.0) 支持[个人账号扫码登录](../login.md)。通过专用浏览器打开官网，核对本人资料后可从工作台打开消息。关联记录只用于本机人工核对，不授予自动收发、查单、改价或发货权限。

[v0.5.0](https://github.com/Treasoni/Xianyuautoagent/releases/tag/v0.5.0) 加入[自动值守](../duty.md)。可按规格配置回复和连续议价，使用独立授权的同机程序对接消息和交付。没有内置闲鱼网页接管或私聊接口。

Xianyuautoagent 是「鱼伴」个人多店辅助客服与模拟交易工作台。可记录渠道权限、配置本地规格、生成回复与报价建议并预演五类交付。[v0.4.0](https://github.com/Treasoni/Xianyuautoagent/releases/tag/v0.4.0) 支持[个人卖家助手](../personal-seller.md)、临时会话、商品关联、议价核对和加密备份。可选的闲管家单店只读向导尚未实店联调。模拟区可选外部模型和通知渠道，初始关闭。

## 使用入口

首次使用、部署和恢复见[操作手册](../../README.md)。服务入口为 `launcher.py`，前端在 `web/`。Windows 便携包和源码包在构建后的 `dist/`，不纳入版本管理。开发协作见[任务表](tasks.md)和[进度](progress.md)。
