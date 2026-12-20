# HeadlessMC 客户端冒烟（最小 NeoForge）
该工作流验证 Minecraft 1.21.1 + NeoForge 在 GitHub Ubuntu 上通过 HeadlessMC 上游 CI 模式启动。上游 MC-Runtime-Test 模组进入本地临时世界，测试脚本独立检查区块文件、世界元数据、正常保存退出信号。仅验证最小环境，不声称加载完整 ATM10、实现 GPU 渲染或完成传统游玩验收。

无外部游戏服务器、无账号凭据、无缓存、无存档或二进制上传。只下载固定上游测试工具，固定校验和；游戏资源由工具在一次性 runner 内按需下载。GitHub 工作流权限为 contents: read，只接受相关路径 main 推送或手动触发。
