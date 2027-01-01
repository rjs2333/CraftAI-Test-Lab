# HeadlessMC 客户端冒烟（最小 NeoForge）
该工作流验证 Minecraft 1.21.1 + NeoForge 在 GitHub Ubuntu 上通过 HeadlessMC 上游 CI 模式启动。上游 MC-Runtime-Test 模组进入本地临时世界，测试脚本独立检查区块文件、世界元数据、正常保存退出信号。仅验证最小环境，不声称加载完整 ATM10、实现 GPU 渲染或完成传统游玩验收。

无外部游戏服务器、无账号凭据、无缓存、无存档或二进制上传。只下载固定上游测试工具，固定校验和；游戏资源由工具在一次性 runner 内按需下载。GitHub 工作流权限为 contents: read，只接受相关路径 main 推送或手动触发。

## 完整 ATM10 8.7 实验
启动器同时指定 Minecraft 1.21.1 和 NeoForge 21.1.268，避免自动选择新版。失败时保留的截图仅供诊断，缺少成功记录或 `result.json` 不能判定通过。

在 [ATM10 客户端工作流](https://github.com/rjs2333/CraftAI-Test-Lab/actions/workflows/atm10-87-headlessmc-smoke.yml) 选择含截图测试的分支，点击 **Run workflow**。运行成功后，下载同一次运行的 `atm10-client-evidence`（保留 3 天），对照 `result.json` 中的运行 ID 和提交，查看 `world.png` 中的地形与 HUD，以及 `inventory.png` 中的背包和物品列表。仍需目检画面是否完整。

测试按固定官方清单临时下载整合包和覆写配置，在 MC-Runtime-Test 5.1.0 的 `tickHook` 中加入截图步骤。客户端进入临时新档后，使用 Minecraft 原生截图接口，打开并关闭背包，再交回上游流程保存退出。校验器检查 NeoForge 21.1.268、加载记录、玩家入档、区块落盘、停服保存信号和两份不同的 PNG。不上传存档、游戏日志或整合包。这是整包客户端冒烟，不测试 CraftAI 联动或硬件帧率。
