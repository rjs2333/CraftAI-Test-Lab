# GitHub 一次开档验收

工作流：`.github/workflows/craftai-p0-same-world.yml`。在 `rjs2333/CraftAI-Test-Lab` 的 `qa/p0-same-world-delivery-diagnosis` 分支推送候选后启动。仅 GitHub 托管 Linux、`contents: read`，无 secret、手工指纹或 GitHub Environment 审批。没有真实工作 Runtime 就在下载游戏前失败，**不会换成假动作跑绿**。

## 准备一轮

1. 将真正的交货、诊断、原生观察合成一个 **CraftAI 候选 commit**，其对应的公开 GitHub SHA 填在版本库内的 `qa/p0-same-world/product-ref.txt`。脚本自动校验该修订是否正确、构建产品并记录 SHA256；这不是需要用户提供的指纹。
2. 同档 QA 把 `craftai.qa.P0ProductRuntime` 与夹具一起提交。类须实现 `P0OneWorldHook.Runtime`，提供 public 构造 `(IntegratedServer, ServerPlayer, NumenPlayer)`。往返异步动作回执只能来自候选产品；一次错误即可按正常方式退出，但评分不能通过。
3. 使用以上工作流。构建分两步：先走主项目 `./check all` 核对 .268/SDK 锁，再构建夹具。使用同一临时 HeadlessMC 目录预取依赖并启动，复用同一缓存，不跨公开仓库存放 Minecraft 本体、游戏存档或整合包。最终仅挂载 MineAI 0.1.4、Mekanism 10.7.19.85、CraftAI 候选与本轮 QA witness。

工作流实际执行的命令：

```bash
python3 -B qa/p0-same-world/run-github.py \
  --product "$PWD/.p0-product" --kit "$PWD/.p0-kit" --nbt "$PWD/.p0-nbt" \
  --tmp "$RUNNER_TEMP" --report "$RUNNER_TEMP/p0-evidence.json"
```

此处从 CraftAI 已公开的 `74bd041e0f448aa36547c1138e3b723f2d83f7bb` 读 .268 进程收尾和下载锁，从 `2c61f63c0780485088d82d171978eda1c210a643` 读独立 NBT 工具。固定 SDK 版本 Minecraft 1.21.1、NeoForge 21.1.268，Java 21 启动 Minecraft、Java 25 执行已锁定的 HeadlessMC。JVM 只有本次临时游戏目录、自动生成的 run nonce 和 `p0_same_world` 模式；宿主使用同一个真的已绑定 MineAI 伙伴和创造超平坦存档。

## 看结果

- 只有实际启动的唯一客户端正常退出、独立 Python 确认进程会话安静、世界锁释放、Anvil 读回箱子实存数量且全部同档评分通过，才上传 `craftai-p0-single-save-evidence`。产物含候选 SHA、两只 Jar 的自动摘要、交货分账、四条真实 observe、原生 diagnose，以及按顺序独立记录的 TAKE、PUT、FEED、TAKE、PUT 五次原生回执。记录是否发生原生 owner 回复，不把原生规则自动允许写成手点批准。
- ❌ 若停在 `product_runtime_missing`，尚未启动客户端；若只有 `P0_HOST open_world` 而无 `save_written`，不是实机通过。原始日志、游戏、用户标识或目录不会上传。
- `--stage-only` 可以检查依赖、产品构建和夹具打包，**不会启动游戏，也不会生成通过报告**。`--reuse-inputs`/`--reuse-runtime` 仅用于本地无启动验证，已有依赖仍按官方锁校验。此入口不调用模型；模型接入应另标结果，不能据此宣称自然语言模型已端到端通过。

## 真实模型联合回归（另选工作流，仍只开一个新档）

在 Test Lab 的 **Protected CraftAI P0 same-save model delivery** 手动触发一次（主分支，不需填额外参数）。仍使用现有 GitHub 两个 protected Environment 与主用配置，没有新密钥、手填指纹或曝露给游戏的访问值。先跑无 Key、无游戏的命名空间检查；正式游戏在隔离的无网、非管理员子进程运行，模型连接在外层。标定真实 product pin 为 `78af5cae10a184af2d9ffbb28530cba693bc33d3`。

只有六次实际模型工具选择都已落到同档原生回执（自然工单、拿现成→入箱→投料→拿成品→再次入箱），才允许在游戏真实退出后发第七次模型请求。等待产出不询问模型。第七次返回必须与从独立存档读到的箱存相符。没有自动重试；任何真正的模型改道、错误工具选择、原生失败、闭档独立证据缺失，都不是通过。旧原生模式不调用模型。每次选择走签出的正式 CraftAI World 注册工具及它的原生生产 backend。QA 将真实 Minecraft 证据接入 World 的桌面事件接口，不模拟 Lua 返回：World 发出的固定脚本由同一存档的原生 MineAI SDK 求值。World 的动作必须和一笔同 ID 的实际原生回执匹配，最终另从关闭后的存档复核。指箱正例使用真实同档主人视线射线；此轮不冒充正式桌宠桌面客户端、真实点击选箱反例或 P1 机器示范端到端。

产物只包含模型用过的工具类型、已核模型身份标记、快照数字、真实动作回执与独立复核，不上传 Key、URL、对话正文、主机/玩家信息、世界文件或完整 console。
