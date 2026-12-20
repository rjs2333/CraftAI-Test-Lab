# 受保护的真模型备料盲测（待审核，不执行）

这是三台独立业务 runner 加一个空审批 job 的实验候选，不是实时同进程联调或正式部署。已验前置分别是 [三 runner 真游戏、首末无 Key 替身](https://github.com/rjs2333/CraftAI/actions/runs/50607737086)、[单 VM 无 Key 真游戏](https://github.com/rjs2333/CraftAI/actions/runs/50606199683)、[既有主用一次短探针](https://github.com/rjs2333/CraftAI-Test-Lab/actions/runs/50599821699)。旧成功不证明这次模型会主动调用工具、采用新观察，或当前仍有两次额度。本候选尚未接真 API、领取真实审批、部署或触发新运行。

## 可审核范围

- `gate` 使用独立空环境 `mineai-proof-approval`，`permissions: {}`，只印一行固定结果，不 checkout、不读工件、不传 provider secrets，不联网跑模型，不写仓库。该 run 的 gate 成功后其余 job 才能运行。
- first 和 last 沿用 Test-Lab 的既有 `mineai-test`，**不修改这个共享环境的审批设置**。两步各自要求同一成功的 gate，且每步只在唯一模型请求处读取并独立核 exact-run grant 后才可申请一次真实请求。只执行已审核的 Python 标准库 client，另有不保留凭据的 checkout、小工件读写与 runner 验证；不装 Java、不下载、运行或导入游戏/依赖。
- middle 不引用 environment、provider secrets，也没有任何模型请求。GitHub 的 checkout、工件下载及上传仍使用平台自身短期令牌，checkout 不保留凭据；`env -i` 启动的游戏进程只获所需白名单配置，不获这些平台令牌或 provider Key。中间作业按完整 SHA、run、attempt、repo、commit、本地 call ID 和固定目标验白名单工件，再在固定 CraftAI 公开版本 b062e57961988d081ca4fe832eeaefcde1a7e010 的原有 .267 夹具回放。overlay 只适配端口标识/结构，不增加游戏权限：真实工具仍只有 workshop.bag.gap，固定 Minecraft 铁锭、目标 32、只读。游戏不接受模型生成的 Lua，不给本地答案；独立读同一伙伴 NBT 和库存账本后才封回执。
- 首轮使用 tool_choice=auto；模型没自己选择正确的单个合法工具就失败。外部响应只在首个受保护进程验选择；provider call ID、参数的原始字节和响应正文均不传。工件改用仅由 GitHub run、与模型完全无关生成的 `call_craftai_<run>` 加固定工具和类型化参数。末轮核同 run 两份完整 SHA，再用同一个本地 ID 重构固定助手工具消息和工具回执。回执只传主背包实际数量和目标，不把已算出的缺口放入工件或末轮提示；校验器独立相减核末轮 JSON，没有兜底答案。不打印真实主机、模型 ID、Key、响应体或请求体。
- 每阶段本机先占请求位再尝试，直连批准的 HTTPS primary，不重定向、不重试、不走备用；手动 rerun 被拒。授权运行最多两次线上尝试。超时结果未知也占用，不用额外探针补核。响应模型标识必须与已批准的精确模型一致，必须能回报 token usage；若服务不提供兼容工具调用、同一模型标识或可执行的费用边界，按未通过处理，不换下一个供应商。

## 两个环境与最低权限

只在 `rjs2333/CraftAI-Test-Lab` 内考虑部署。新环境 `mineai-proof-approval` 必须预先由有权主持人创建，仅允许 `main` 部署；不放 secrets、vars 或第三方规则，只指定主持人一个账号为 Required reviewers。关闭 Prevent self-review，允许同一账号发起及正常审批；同时关闭 Allow administrators to bypass configured protection rules，单人仍须走 **Review deployments**，不是管理员跳过审核。保留 `mineai-test` 原有保护规则和原有工作流，不动共享审批设置。审批环境不存 grant，真正模型配置只来自原 `mineai-test`：

| 必要名称（只列名称） | 接触范围 |
| --- | --- |
| MINEAI_PROTECTED_BASE_URL | 既有环境中由主持人核对的同一 primary HTTPS 地址，必须是 masked secret；仅首末请求步骤 |
| MINEAI_PROTECTED_MODEL | 既有环境中由主持人核对的同一 primary 型号，必须是 masked secret；仅首末请求步骤 |
| MINEAI_API_KEY | 原主用 Key，不复制、更换、读回或向中间作业映射 |
| MINEAI_PROTECTED_RUN_GRANT | 一次性主持人授予 `实际 GitHub run ID:完整已审核 SHA`；仅首末步骤，不是 provider Key，也不是 workflow 参数 |

不引用原来的普通 `MINEAI_API_BASE_URL` / `MINEAI_MODEL` vars（常规 GitHub job 日志可能显示实际值），不删除或改动 vars。缺任何一项则拒绝，不打印内容。保持既有两个遮罩绑定，运行前只核名称与归属，不读真实值。本候选不写配置、不代开权限，不把秘密写到 workflow_dispatch 参数、仓库、Artifact、日志或替代环境。审批 job 没有仓库权限，其余 job 的 `contents: read` 只供既有 checkout，不新增 PAT、公开访问或扩展 secret 受众。

普通 GitHub-hosted job 各自新 VM，另以同次运行的临时 boot 摘要核三台不同。工作流在同一次运行内只引用既有 primary 的同名配置，主持人须在启动前核实且两轮期间不编辑提供商、型号或保护环境；这不是对管理员同时更改配置的防护证明，不发布端点/配置哈希。发生修改或主持人不能确认是否变化，不启用或中止运行，不继续用已产生的调用。

## 主持人核成本和一次性执行

1. 在既有提供商控制台对照同一个已登记 primary：账号/项目/具体模型、今日使用额、该 Key 或项目有效限额、钱包剩余额以及用户的本次授权余量；取上述可用值的最小值。核当前输入、输出、可计费推理、固定最低费、舍入量与必要汇率。只读官方账单/费用控制，不发探针，不读取或粘贴真实 Key 值。
2. 代码的两个请求均要求 max_tokens=128，单消息体最多 3072 字节；预算每轮按最多 4096 输入、128 输出（含实际可计费的推理）保守估计。输入 4096 必须按供应商实际 tokenizer/聊天开销核实，不能拿字节数当无条件 token 保证；响应使用量检查不能替代事前的服务侧硬额。若提供商不承诺费用、token 或硬限额，或者余额、费率或授权无法核实，**不发**。
3. 可在普通、本地、无 Key 环境复用已验的静态成本计算器，把 P/Q/MIN/ROUND/BAL 替换为主持人从控制台拿到的保守数字，不传到公开 workflow 参数：

       python3 -B qa/bag-gap-cross-job/protocol.py budget --remaining BAL \
         --input-cny-per-million P --output-cny-per-million Q \
         --turn1-input-max 4096 --turn2-input-max 4096 --output-max-each 128 \
         --per-request-minimum MIN --billing-quantum ROUND

   逐请求取最低收费与按上限预计的费用之较大者、各自向上按结算量取整再加总。超额退出 2，只作算术，不代替授权、不保证第三方账单。本开发回合未读实际费率或余额，**不能给出真实数值**。
4. 默认不安装到 main。只有根独立复核、主持人获准确认上面条件且独立的空审批环境已配置好，才考虑把此候选审阅后的版本装到已审核 main。先确认无其他运行占预算、没有指向在途运行的旧 grant；两轮期间不改主用。按 [GitHub 官方设置](https://docs.github.com/en/actions/how-tos/deploy/configure-and-manage-deployments/manage-environments) 实际核回审批环境的指定人员、分支与禁止绕过设置；只在组织策略与现有权限都允许时启动。用审查后的实际 full SHA 手动 dispatch **一次**：

       gh workflow run craftai-bag-gap-protected.yml --repo rjs2333/CraftAI-Test-Lab --ref main \
         -f reviewed_commit=FULL_REVIEWED_SHA -f budget_approved=true

5. **先见等待、再发 grant、最后批准。** 在 GitHub 运行详情找到精确 run ID、提交、attempt=1、main、发起人和 `workflow_dispatch`；页面应显示 `gate` 的 **Review deployments / Waiting**，目标 `mineai-proof-approval`，且 `first/middle/last` 尚未执行。再到 **Settings → Environments → mineai-test → Environment secrets** 写 `MINEAI_PROTECTED_RUN_GRANT=<实际 run ID>:<完整 SHA>`；这只临时设置本工作流的新授权项，不变更共享审批规则或原 Key。核对 run 仍停在同一个 gate，再在 run 页面走正常 **Review deployments → Approve and deploy**，不要选 Start all waiting jobs。两轮都用这一 grant，不能换给其他 run；运行完成或已取消且没有活跃 job 后移除。若看到 gate 已自行通过、待审的不是目标环境、grant 未及时写入、审批被拒绝/取消，或者期间 SHA、授权或额度发生变化，**不要发 grant，也不要补批准或重跑**，中止并保存仅状态的回执。明确禁止在任何没有观察到正确 pending gate 的 run 上先发 grant。

   GitHub 可自动创建同名的未保护环境，因此单靠 YAML 的 gate 成功不能证明人工审批已经开启；必须事前预建并复核配置，且亲眼看见正确的 pending 状态后才能写指定 run 的 grant。GitHub 确认[环境 secrets 在 job 开始时读取](https://docs.github.com/en/actions/reference/security/secrets#when-github-actions-reads-secrets)，[run ID 在仓库内唯一且 re-run 不变、attempt 每次递增](https://docs.github.com/en/actions/reference/workflows-and-actions/variables#default-environment-variables)。另一 dispatch 即使复制输入与预算勾选也过不了 exact-run 检查；原 run 的手动 re-run 会被拒绝。此保护限已审核代码、主持人独占 grant 发放与环境配置不变，不是 provider 硬额度、其他工作流的付费锁，也不保证平台异常重放下的全局恰好一次。需要这类保证要另审独立持久化领单或 provider 端的硬限制。审批/取消/首次部署行为仍待真实无 Key 审核，当前只有本地结构与仿真证据。

   不使用 push、PR、pull_request_target、自动重试/备用；失败只回报阶段，不打一轮额外请求。公开只有脱敏合规/次数、入出 token 与实际缺口等测试计数；档与原始答复不外传。若主用文档表明必须使用服务端原始 call ID，或不能确认它支持无状态重构，停止本公开方案；不把原始 ID 加入工件。若审查确认兼容但正式发送末轮时仍收到错误，按本次未通过停止；非成功响应不能自动证明恰是 ID 原因，不读取/公开响应正文，不重试。

如果无法在空环境走正常人工审批、在既有环境安全设置精确 run 授权、核预算，或主用不支持所需只读工具，就不启用这个真实候选。保留已通过的独立三 VM 无 Key 真游戏与本地伪 HTTPS 对照；不要改共享审批绕关、同机塞 Key、公开 vars、试备用、发多轮试探或跨新账号。

本地预检（零网络）：

    python3 -B qa/bag-gap-protected/test_offline.py
    # 可选结构核对：用本机已有 PyYAML，不是工作流或业务 job 的依赖
    python3 -B qa/bag-gap-protected/test_approval_workflow.py

主机、模型与额度上限需要运行前独立核；不在开发预检中尝试访问真实接口。
