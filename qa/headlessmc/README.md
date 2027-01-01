# HeadlessMC 客户端冒烟（最小 NeoForge）
该工作流验证 Minecraft 1.21.1 + NeoForge 在 GitHub Ubuntu 上通过 HeadlessMC 上游 CI 模式启动。上游 MC-Runtime-Test 模组进入本地临时世界，测试脚本独立检查区块文件、世界元数据、正常保存退出信号。仅验证最小环境，不声称加载完整 ATM10、实现 GPU 渲染或完成传统游玩验收。

无外部游戏服务器、无账号凭据、无缓存、无存档或二进制上传。只下载固定上游测试工具，固定校验和；游戏资源由工具在一次性 runner 内按需下载。GitHub 工作流权限为 contents: read，只接受相关路径 main 推送或手动触发。

## 完整 ATM10 8.7 实验
启动器同时指定 Minecraft 1.21.1 和 NeoForge 21.1.268，避免自动选择新版。失败时保留的截图仅供诊断，缺少成功记录或 `result.json` 不能判定通过。

在 [ATM10 客户端工作流](https://github.com/rjs2333/CraftAI-Test-Lab/actions/workflows/atm10-87-headlessmc-smoke.yml) 选择含截图测试的分支，点击 **Run workflow**。运行成功后，下载同一次运行的 `atm10-client-evidence`（保留 3 天），对照 `result.json` 中的运行 ID 和提交，查看 `world.png` 中的地形与 HUD，以及 `inventory.png` 中的背包和物品列表。仍需目检画面是否完整。

测试按固定官方清单临时下载整合包和覆写配置，在 MC-Runtime-Test 5.1.0 的 `tickHook` 中加入截图步骤。客户端进入临时新档后，使用 Minecraft 原生截图接口，打开并关闭背包，再交回上游流程保存退出。校验器检查 NeoForge 21.1.268、加载记录、玩家入档、区块落盘、停服保存信号和两份不同的 PNG。不上传存档、游戏日志或整合包。默认的 `stock` 只测整包客户端，不测试 CraftAI 联动或硬件帧率。

## 同伴回归

在 [客户端工作流](https://github.com/rjs2333/CraftAI-Test-Lab/actions/workflows/atm10-87-headlessmc-smoke.yml) 选择场景，也可用 GitHub CLI：

```sh
gh workflow run atm10-87-headlessmc-smoke.yml -R rjs2333/CraftAI-Test-Lab --ref main -f scenario=world
```

- `companion`：在 494 个原包 JAR 通过检查后，加入指定提交构建的模组、MineAI 0.1.4 和测试夹具。由协议客户端请求真实游戏中的同伴背包，适合先查模组改动。
- `world`：同一套游戏步骤，改由真实 World 插件执行发现、只读配对及两次 `craftai_bag_gap`。每次先确认没收到新消息时拒绝查询，再给隔离事件宿主一条合成消息：“你自己背包有多少铁锭，凑 32 个还差多少？” 不启动日常桌宠或模型。
- 指定版本时追加 `-f product=模组完整提交号` 或 `-f plugin=插件完整提交号`。`companion` 可直接测模组仓库分支上的提交。`world` 仅接受 [approved-world.txt](approved-world.txt) 中同一行的组合。新组合经审查后，在测试仓库 main 清单中加入一行：模组和插件的 40 位提交号，中间一个空格。World 仅在 main 的 mineai-test 环境用只读凭据浅检出指定提交，核对版本后才运行构建脚本。

测试夹具在临时新档召唤同伴，向她的背包放 5 个铁锭，第一次查询通过后改为 12 个。第二次必须来自更晚的游戏刻。改动由夹具完成，不是同伴采矿。若失败，先看最后的阶段：`ready` 后检查配对和首次读取，`first` 后检查换料，`changed` 后检查第二次读取，`done` 后检查断开和正常退出。

私聊、旧档、模型设置都不是输入。回环端口和令牌在运行器上临时生成。公开产物仅含新档的两张截图和通过校验的 JSON，不上传游戏日志、连接配置、宿主目录或存档。测试不覆盖自主决策、跨档记忆或重启读档。
