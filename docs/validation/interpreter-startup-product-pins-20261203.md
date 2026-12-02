# 解释器启动优化与产品 pin（2026-12-03）

Runtime `8e234538b1bd0463e29b96da1f9b6d5fc16cf73c` 已完成 Apple/Linux 定向验证，iPad、Mac、Linux、Android 的 Runtime pin 同步到该提交，保留既有提交身份并快进集成。

实现包括 2,048 页按需解码缓存、32 项热页槽位表与尾调用跨页续跑、稳定 DataTlb 与零页隔离、每方向 32 项拒绝准入缓存，以及冷解码融合类型筛选。iPad `trames-cpu/cache-stats` 提供编译期诊断，生产默认关闭。

同一 Apple 宿主四轮交错测量：code-server --version 的 1 CPU 中位耗时 8.263 → 4.982 秒，4 CPU 为 7.256 → 4.347 秒；gzip 1,753.362 → 1,717.733 ms。峰值 RSS 中位数分别增加约 44 MiB / 153 MiB。版本查询不代表浏览器首屏或真机验收。

Apple/Linux 各 87 个解释器单测及 6 个集成测试通过；Apple 差分 154 项、Linux 原生差分 159 项通过。两平台严格 Clippy、iOS device/simulator 解释器检查和实际 CLI 构建通过。四个产品 pin 与现有执行边界脚本检查通过（Android 使用 Runtime 边界脚本，未构建 APK）；未重复执行未受影响的整套硬件、网络、图形验收，也未安装或上传产品。

[实现、限制与原始证据](https://github.com/project-trames/trames-runtime/blob/8e234538b1bd0463e29b96da1f9b6d5fc16cf73c/docs/validation/interpreter-startup-20261203.md)。不稳定零页隔离作为合理的结构优化保留，不因当前样本只有一次该类准入而撤掉。跨 syscall 的数据页借用和文件映射准入仍需进一步建立所有权及计费契约。

[配对 pin 与边界检查回执](interpreter-startup-product-pins-20261203/pins.json)。
