# CraftAI Test Lab

整合包维护者和测试者可以用这个仓库验证官方 ATM10 8.7 客户端能否进入单人世界、保存区块并正常退出，无需在本机搭建游戏环境。先从下方一键入口查看已有运行记录；需要重新验证时，再按步骤发起测试。

这个公开仓库只存 Minecraft 测试脚本。游戏本体、整合包、存档和凭据不上传，也不进缓存。每轮由 GitHub 托管运行器从官方来源临时准备环境。

## 一键跑 ATM10 8.7 客户端

**[打开 ATM10 一键测试入口](https://github.com/rjs2333/CraftAI-Test-Lab/actions/workflows/atm10-87-headlessmc-smoke.yml)**

1. 登录拥有此仓写权限的 GitHub 账号，用浏览器打开上方链接。手机 App 看不到 Actions 按钮时，用手机浏览器打开；页面太紧可切换「桌面版网站」。
2. 点 `Run workflow`，保留默认分支 `main`，再点绿色 `Run workflow` 确认。版本固定，不填任何参数。
3. 打开最上方的新运行。绿色代表通过；展开 **Require saved world and clean shutdown evidence** 可以看到进世界、区块落盘和退出回执。如果失败，先看第一个红色步骤，把运行链接交接给维护者；不要连点重跑。

不需在自己的电脑下载 Minecraft，不需填微软账号、API Key 或 GPU。流程会自动准备 Java 21、官方 ATM10 标准版 8.7、Minecraft 1.21.1 / NeoForge 21.1.268、HeadlessMC 和 Xvfb 软件渲染。每次创建一个临时单人世界，保存、正常退出后结束；不是长期开着让人连的服务器，也不保留存档。下载仍会发生在 GitHub 云端，只是不需要人手动配。

已验证的 [通过记录](https://github.com/rjs2333/CraftAI-Test-Lab/actions/runs/50594873034)：494 个包内 JAR 就绪，其中 490 个在加载器日志中被匹配；本地测试玩家进入新世界，区块落盘，客户端正常退出。约 6–7 分钟是该次参考耗时，取决于排队、下载和加载。没有测试帧率、模型联调，也没有把每个模组的玩法逐项验收。

终端可选（不需要为了这一步安装）：已登录的 GitHub CLI 用户执行：

```sh
gh workflow run atm10-87-headlessmc-smoke.yml --repo rjs2333/CraftAI-Test-Lab --ref main
```

GitHub 菜单参考：[手动运行工作流](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/manually-run-a-workflow)。

## 其他入口

- [客户端安装前置检查](https://github.com/rjs2333/CraftAI-Test-Lab/actions/workflows/atm10-87-preflight.yml)：只准备资源和安装 NeoForge，不进游戏。
- [专用服务端冒烟](https://github.com/rjs2333/CraftAI-Test-Lab/actions/workflows/atm10-87-server-smoke.yml)：单独的服务端测试；只有本次接受 EULA 并授权才可启动，不把其结果替代单人测试。
- [HeadlessMC 测试实现](qa/headlessmc/README.md)：最小基线与完整客户端的区别。
- CraftAI 自身源码及 Java 核心回归在 [CraftAI](https://github.com/rjs2333/CraftAI)，不和整合包的结果混在一起。

换到其他整合包或 ATM10 新版本时，应先为它核准官方文件和加载器版本。不要只改显示名称来冒充升级，也不要上传整合包二进制以省下载。
