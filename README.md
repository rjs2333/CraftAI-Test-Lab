# CraftAI-Test-Lab

这里用可重复的实验检查 [CraftAI](https://github.com/rjs2333/CraftAI) 的工坊交货、故障诊断和配方学习。比如，订单需要 8 份铁粉，箱里已有 2 份、机器在制 2 份、玩家又放入 2 份，同伴应当只新做 2 份。同伴一共要搬入 4 份。评分器会分开核对搬入量、新制量和最终库存。

这是测试工程，不提供玩家安装包。模组源码与 Java 核心回归在产品仓库。要查评分规则，先做离线测试；只想知道 ATM10 能否进入新世界，可直接打开 [ATM10 8.7 客户端冒烟测试](https://github.com/rjs2333/CraftAI-Test-Lab/actions/workflows/atm10-87-headlessmc-smoke.yml)。

## 先验证评分器

在仓库根目录使用 Python 3.12 或 3.13，无需安装第三方包、启动游戏或配置模型。Windows 可用 `py -3.13` 选择解释器，Ubuntu 用 `python3`。

```sh
python -B -X utf8 -m unittest discover -s qa/p0-same-world -p "test_same_world.py" -v
python -B -X utf8 -m unittest discover -s qa/p0-same-world -p "test_native_closeout.py" -v
python -B -X utf8 -m unittest discover -s qa/cross-pack-blind -p "test_score.py" -v
python -B -X utf8 -m unittest discover -s qa/cross-pack-blind -p "test_memory_live.py" -k IndependentReceiptContract -v
python -B -X utf8 qa/mineai-api/check.py --self-test
```

前四组应分别显示 `OK`，依次检查同档评分、关档读数、两套配方和单档四轮记忆。它们只用合成数据。最后一条用虚拟请求检查端点协议，应显示 `PASS dummy-only`。**只传 `--self-test`**；其他参数组合会进入读取真实配置的分支。

要复核自己的 P0 回放，按 [`replay()`](qa/p0-same-world/test_same_world.py) 准备同一会话从 `open` 到 `close` 的 JSON 事件数组，再运行：

```sh
python -B -X utf8 qa/p0-same-world/score.py events.json
```

[fixture.json](qa/p0-same-world/fixture.json) 是判定规则，不能当事件输入。`score=accept` 说明收据自洽；`reject` 时先查 `reason`。例如关档时箱内只剩 7 份，应得到 `save_closeout`。要证明游戏实际保存了 8 份，还须由原生流程独立读档。

## 选择要验证的结论

| 目标 | 入口 | 通过代表什么 |
| --- | --- | --- |
| 同一存档交货与诊断 | [P0 交货与诊断](qa/p0-same-world/README.zh-CN.md) · [关档复核](qa/p0-same-world/native_closeout.py) | 交货不重复，能分清原料不匹配和输出堵塞；再次遇到堵塞时少查至少一次。探测次数不等于模型请求次数。 |
| 换配方后能否选对投料量 | [配方对照](qa/cross-pack-blind/README.zh-CN.md) · [评分](qa/cross-pack-blind/blind_score.py) | 8 份原料做 6 份铁粉，Direwolf20 1.21（1.25.0）按 1→1 剩 2 份，ATM10 8.7 按 4→3 剩 0 份。还要先查到当前配方，再首次选对。 |
| 自写笔记是否有用 | [单档四轮](qa/cross-pack-blind/MEMORY-LIVE.zh-CN.md) · [判定](qa/cross-pack-blind/memory_close.py) | 首轮交货后记下配方，接下来两轮不再查方也能正确生产；第四轮读到过期笔记后查新配方，首次就选对投料量。四箱各存 6 份。 |
| 整合包能否启动 | [客户端预检](.github/workflows/atm10-87-preflight.yml) · [客户端冒烟](.github/workflows/atm10-87-headlessmc-smoke.yml) · [服务端冒烟](.github/workflows/atm10-87-server-smoke.yml) | 预检会下载并检查文件，不启动客户端。客户端冒烟检查单人世界、存档和退出。服务端默认只审计归档；已接受 EULA 并授权本次测试后，才可勾选 `eula_accepted`，启动两次验证数据持久化。 |

两套配方实验只加载必要模组和[指定配方](qa/cross-pack-blind/recipe-facts.json)，两个存档各自从头开始。四轮记忆实验在一个存档里把同一 ID 的配方从 1→1 改为 4→3。两者都不测跨存档记忆迁移。ATM10 冒烟用的是上游整合包和测试夹具，不代表 CraftAI 通过整包联调。

## 在 CI 中复核

### 测大肥鱼能否读到 ATM10 里的变化

在 [ATM10 客户端工作流](https://github.com/rjs2333/CraftAI-Test-Lab/actions/workflows/atm10-87-headlessmc-smoke.yml) 选 **Run workflow → main → world**。用默认版本，或从[已审查的版本组合](qa/headlessmc/approved-world.txt)选一行，依次填写 `product`（模组）和 `plugin`（World）。要立即测模组分支，选 `companion` 并填上新提交的 40 位编号；这条路径不加载 World。

看同次运行的 `atm10-client-evidence/result.json`：确认 `scenario` 和版本，再看同伴的铁锭是否从 5 变成 12、离 32 个还差的数量是否从 27 变成 20。两张截图分别展示世界和玩家背包；同伴的读数以回执为准。[场景与排查](qa/headlessmc/README.md#同伴回归)

### 只测 ATM10 8.7 客户端

有仓库写权限的维护者可在浏览器打开[客户端工作流](https://github.com/rjs2333/CraftAI-Test-Lab/actions/workflows/atm10-87-headlessmc-smoke.yml)，点 **Run workflow**，分支选 `main`，确认一次即可。手机上看不到按钮时可切换到桌面版网站。也可改用已登录的 GitHub CLI：

```sh
gh workflow run atm10-87-headlessmc-smoke.yml --repo rjs2333/CraftAI-Test-Lab --ref main
```

临时运行器负责下载，用 Java 21、HeadlessMC 和 Xvfb 软件渲染启动游戏，无需提交玩家账号或模型密钥。检查 **Require saved world and clean shutdown evidence**：本地玩家进入一个新世界、区块落盘、正常退出。脚本[加入测试模组前要求恰有 494 个 JAR，启动后要求加载记录匹配至少 400 个 JAR 文件名](qa/headlessmc/verify_atm10_smoke.py)，不代表逐个验证了模组玩法。失败时先看首个失败步骤，用[最小客户端测试](https://github.com/rjs2333/CraftAI-Test-Lab/actions/workflows/headlessmc-client-canary.yml)区分基础环境与整合包问题。

### 复现 PR 离线检查

向 `main` 提 PR 时，[离线工作流](.github/workflows/craftai-lab-offline-contracts.yml) 只监听 P0、跨包、背包目录及指定的两个工作流文件。它实际运行下面两组测试，不会单独跑背包目录的用例。只改根目录 README 不会触发它。

在干净的 Ubuntu 24.04 Bash 环境可复现这两组检查；完整套件使用 Linux 的 FIFO、文件标志和 Bash，不能直接照搬到原生 Windows。

```bash
set -e
clean=(env -i "HOME=$(mktemp -d)" PATH=/usr/bin:/bin LANG=C.UTF-8)
"${clean[@]}" /usr/bin/python3 -B -m unittest discover -v -s qa/cross-pack-blind -p 'test_*.py'
"${clean[@]}" /usr/bin/python3 -B -m unittest discover -v -s qa/p0-same-world -p 'test_*.py'
```

未提供配套工具仓或 World 源码时部分测试会跳过。检查末尾的 `skipped` 和具体原因。[不调用模型的原生 P0 工作流](qa/p0-same-world/GITHUB-RUNNER.zh-CN.md) 仅在推送到 `qa/p0-same-world-delivery-diagnosis` 且改动匹配路径时启动游戏，不随普通 PR 运行。

### 需要真实模型时

由维护者确认提交、环境保护和调用预算后，在原仓 Actions 选择 [Protected CraftAI P0 same-save model delivery](https://github.com/rjs2333/CraftAI-Test-Lab/actions/workflows/craftai-p0-real-model-same-world.yml)，分支选 `main`。选择 `assay` 前请确认要验证的范围：

| `assay` | 范围 | HTTP 尝试上限 |
| --- | --- | --- |
| `p0`（默认） | 一档：下单、五次交货动作、关档后核对箱存；诊断由原生夹具另验 | 7 次 |
| `cross-pack-thin` | 两个独立作业分别测试基础和目标配方 | 每档 7 次，共 14 次 |
| `recipe-memory` | 同档四轮，分别使用新上下文 | 共 14 次，包含至多一次工具回复格式纠正 |

工作流限定首次运行，先走 `mineai-proof-approval`，再用 `mineai-test`，隔离预检通过才向调用步骤提供模型配置。`p0` 还需要对固定 World 提交的只读访问。不要把密钥、地址、原始对话、游戏日志或存档放进源码、工单或公开产物。独立的[端点探针](.github/workflows/mineai-model-endpoint-probe.yml) 默认 `run_live=false`；开启后最多发一次真实请求，不能替代游戏验收。

## 版本边界与维护

Lab 按 Git 提交定位实验。P0 的 [Java 测试模组](qa/p0-same-world/resources/META-INF/neoforge.mods.toml) 版本 `0.0.1` 只标识测试夹具。[构建脚本](qa/p0-same-world/run-github.py) 使用 Minecraft 1.21.1、NeoForge 21.1.268、MineAI/Numen 0.1.4、Mekanism 10.7.19.85 和 Observer `0.2.1-flint-trial-nf268`。

- [产品](qa/p0-same-world/product-ref.txt) 锁在 `78af5cae`，运行工具和 NBT 读取器分别取自 CraftAI 的 `74bd041e`、`2c61f63c`；真实模型 P0 另锁 [World](qa/p0-same-world/world-ref.json) `3f79fab0`。CI 配置 JDK 21、25，World 路径还使用 Node.js 24.24.0。P0 使用临时创造超平坦世界，不覆盖桌面伴侣应用、玩家生存档或长期记忆。
- 同样使用 NeoForge 21.1.268 的 Ours Craft `1.0.0-rc.1` 不满足旧 Observer 的精确版本约束。背包、配方只读和早期学习实验还依赖 21.1.267，不能混用其证据。
- 迁移到新模组时，保留旧提交用于复现；一起更新引用文件、工作流内的提交及源码树校验、JAR 名、测试模组依赖和 Java 接口。先跑离线测试，再在隔离环境构建并验证关档结果，最后单独申请真实模型测试。
- 升级整合包时重新核对官方发行文件、[依赖清单](qa/atm10/official-file-pins.json)、加载器、配方和验收阈值，不上传游戏本体、整合包或缓存。

### 如何判读受保护实验

在同一次运行的 **Artifacts** 中核对以下摘要，保留期 7 天。作业失败、报告缺失，或结果为 `failed`、`unverified` 时均不能判通过。脚本可能先写出摘要，再因学习目标未达成而退出。

- `craftai-p0-protected-single-save-evidence`：核对产品和 World 提交、五次动作回执及 `model_saved_readback`。本例应为箱内 8、同伴搬入 4、缺口 0。
- `craftai-cross-pack-thin-base` 和 `craftai-cross-pack-thin-target`：两份都要有 `learned=true` 和 `save_verified=true`，余料分别为 2、0。只看产量会漏掉猜对或事后改选的情况。
- `craftai-cross-pack-thin-memory`：看两次复用和过期纠错是否都成立。净省查询步数按“两倍首轮查询数 − 两次复访查询数之和 − 记录次数”计算；可能为零或负数，不能据单次结果宣称普遍提速。

失败时记录运行链接、提交、`assay` 和首个失败步骤，先核对固定版本、检出权限与隔离预检。修复或恢复整套已知可用版本后，重新核准预算并发起新运行。不要点 Re-run、拼接不同运行的证据或复用玩家存档。
