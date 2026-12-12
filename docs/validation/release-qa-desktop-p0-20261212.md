# Mac / Windows P0 完整实测

日期：2026-12-12。范围是当前已接入的完整 P0，非整个三期发布矩阵；Android/iPad 按要求暂停。采用现有 Dev 安装及环境，没有创建额外注册表或部署，没有更新 Stable。

| 项目 | Mac：Debian / arm64 | Windows：Alpine / amd64 |
| --- | --- | --- |
| CLI 12 工作流 | 12/12 passed | 12/12 passed |
| Firefox 本地页面、标题、原生窗口像素、正常退出 | passed（色彩管理修正后复验） | passed |
| 配置模型兼容回归 | passed | passed（工作目录修正后复验） |
| 合计 | 14/14 passed | 14/14 passed |

CLI 覆盖 shell、文件、文本、压缩、hash、Python 标准库与进程线程、Git、curl、SSH 密钥、Node worker、GCC/Make，比较退出码、精确输出及产物哈希。运行前在现有 guest 内补齐缺失工具；包准备需要网络，正式工作流使用本地 fixture。Mac Firefox ESR 在准备阶段由 153.7 升至 153.9；结果适用于准备后的环境。

首轮没有全部通过，两处原因均来自测试框架：

- Mac 原生 PNG 包含显示器 ICC 配置，直接比较 RGB 字节误判。读取 ICC 并转换 sRGB 后，三个标记精确匹配；没有放宽颜色阈值。已重新实际启动浏览器、截图并验证退出。
- Windows 配置单测从 SSH 默认目录执行，Cargo 使用了默认 rustc 1.97.1，而工程要求 1.101。将工作目录设为目标 Runtime 后使用其已有 nightly 工具链，回归通过；没有忽略 MSRV。

仅重跑受影响的 Mac Firefox、Windows configuration，首轮失败报告保留。框架新增回归后 9/9 通过，旧框架 14/14 通过。配置项测试的是共享源码解析模型，不等同安装版覆盖升级/UI 验收；应用工作流使用已安装 Dev 二进制。

所有 guest 已恢复停止；Windows `alpine-native`、`cts` 均为 stopped，QA 临时计划任务为 0。没有运行移动端测试。

## 复现与证据

运行方式见 [操作说明](release-qa-p0-usage-20261212.md)。两端分别执行：

```sh
target/release-qa-tools/bin/python scripts/run-release-gate.py --acceptance --platform windows --targets target/release-qa-local-targets.toml --execute --output target/release-qa-windows-complete-20261212
target/release-qa-tools/bin/python scripts/run-release-gate.py --acceptance --platform macos --targets target/release-qa-local-targets.toml --execute --output target/release-qa-macos-complete-20261212
```

本轮原始报告与证据包保留在：

- `target/release-qa-windows-complete-20261212/`
- `target/release-qa-macos-complete-20261212/`
- `target/release-qa-macos-firefox-icc-20261212/`
- `target/release-qa-windows-config-cwd-20261212/`

每轮 `summary.json` 指向独立 runs 目录的日志、截图和 evidence.zip。配套 [JSON 索引](release-qa-desktop-p0-20261212.json) 保留报告摘要、证据包 SHA-256、测试输入哈希以及按复验结果合并的 28 项结论，未改写首轮报告。

Docker、Cargo、Web/DB、生命周期、gVisor/LTP、Vulkan CTS 和性能套件仍处于矩阵的后续待接入阶段，本报告不声称这些已通过。IME/音频体感仍需人工验收。
