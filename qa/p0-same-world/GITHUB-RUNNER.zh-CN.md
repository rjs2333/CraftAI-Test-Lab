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
