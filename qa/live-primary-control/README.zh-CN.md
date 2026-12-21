# 单目标真模型：独立可信 Test-Lab 控制侧

候选只供审查，未发布、未授权、未派发。游戏版本不是 workflow 输入选择项：控制代码独立固定 CraftAI commit e53f5d4… 和 tree b606547…，GitHub 的输入必须与这两者及当前 Test-Lab 受评审提交一致。先只获取固定对象，验证类型和精确 tree，再做 checkout；核对完整 tracked 内容、权限、禁止额外文件、受审入口的 SHA256；此时还没有任何 API Secret。无 Key 准备阶段结束后，再独立回读源树和四个 JAR、HeadlessMC、17 build pins、启动版本 seed、启动配置与复制进隔离环境的源码；第三次在 trusted final entry 中重核，核好才交给已证明是该树的 Python。没有依赖被执行的游戏脚本报告自己的 SHA，也不把审批当代码签名。

游戏继续使用 R3 真 PID/mount/net/F8、SDK、F7 和双独立关档；模型只见宿主短期业务投影。第一次是原生前置已到而主人尚未批准时，给一句自然目标和唯一 auto 的只读工具；第二次在真实回执和原生关闭双核完成后，只给同次回执及一种无材料提示的 JSON 格式。最终只接受唯一 material 键、实际原料注册名精确匹配，不给否定/额外文字加分。主用 API 请求上限是两次各一次排他 claim，R3 时间/封闭证据不能冒充本次真实调用。

## 必需的受保护设置
- 仍使用已审 main 的 mineai-proof-approval 空审批，以及原 mineai-test 受保护环境与三项现有主用配置。无密钥 staging 不注入配置；第二步只给目标 URL/模型和非公开目的地 pin 来核对，本步没有 API Key/授权 grant；最后 protected step 的可信 Test-Lab shell/Python 才可见 Key。游戏及它的显示驱动/子进程仍是清白环境，独立网络 namespace，仅有只读受限 FIFO。
- 添加非公开 environment secret MINEAI_LIVE_PRIMARY_DESTINATION_SHA256。只有对当时已授权且当前仍有效的原主用做过独立核对的人才设置；不要把目的地、指纹值或 Key 发到聊天、仓库、日志，也不要从一个尚未核对的新地址自动生成。规范化输入为 TLS host（小写域名）、固定端口 443、既有 client 规范化后的 chat/completions 路径、换行、精确批准的模型名、再换行；实际 SHA256 只留受保护环境。若不能独立确认历史配置，请停，不把“当前 HTTPS”冒充“原主用”。指纹仅作白名单完整性核对；原锁定 SDK 保持直接 HTTPS、无代理/重定向/重试/备用，不声称整个宿主设置了 egress 防火墙。
- 唯一新 run 需受确认的原硬限额覆盖两次短请求并仍生效，随后设置专用临时 MINEAI_LIVE_ENRICHMENT_SINGLE_RUN_GRANT＝新 run ID:本次已审 Test-Lab main 的 SHA:上述固定 CraftAI SHA。不能复用任何历史 grant；终态后撤临时 grant，不改主用。保持 attempt=1、exact refs、禁止 debug，不上传消息/存档/工件。模板在真实运行前仍需独审和独立首次验收；控制端未绑定当前真实配置值，未读或使用真实 Key。
