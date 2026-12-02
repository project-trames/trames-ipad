# Docker 发布端口验收修正（2026-12-02）

Mac 的 Docker 完整生命周期现已通过。根因是测试固定使用 `18080`，在 host/full 网络模式下访问到了现有 Techo 服务的 HTTP 404。该模式使用宿主实际端口，见 [网络契约](../architecture/network.md)。

原冻结 Mac 执行器的三段诊断：容器内 `127.0.0.1:8080` 和容器 IP 的 `8080` 均返回 `http-payload`；外层 `127.0.0.1:18080` 返回 `Server: TechoDisplay/1.0` 和 404。原测试 `curl --fail --silent` 因此留下空文件，最终内容断言失败。宿主 Techo 服务保持运行。

修正由 Docker 自动分配发布端口（`-p 0:8080`），再从 Docker inspect 读取实际端口，校验数字范围并访问该映射。默认 runc、overlay2、bridge、PID1/seccomp、HTTP 内容、exec、容器 DNS、优雅停止、daemon 重启、持久卷和完整清理断言全部保留。没有修改 Runtime、网络模式、权限或超时。

| 定点回归 | 结果 |
| --- | --- |
| Mac HVF，4 核，原冻结二进制 | 通过；实际发布端口49152，HTTP/exec/DNS/卷/重启/清理均完成 |
| Linux native | 通过，5.91 秒；原始结果文件与原生一致 |
| Linux kvm-smccc-1 | 通过，62.86 秒；原始结果文件与原生一致 |
| Linux kvm-smccc-4 | 通过，80.50 秒；原始结果文件与原生一致 |
| Linux kvm-mmio-1 | 通过，72.66 秒；原始结果文件与原生一致 |
| Linux kvm-mmio-4 | 通过，92.76 秒；原始结果文件与原生一致 |

Linux 夹具提交：`a2983214d1a3360b4e195a5ee10c42e90071442b`。其余生产代码、Runtime pin 和已通过结果保持原身份；未重新编译或重复完整产品矩阵。Linux 的新夹具复用原离线根文件系统，仅替换新副本中的脚本；原冻结夹具 hash 在回归前后保持一致。后续使用已有冻结服务 bundle 时，应重新预置/冻结该脚本版本，不能继续把旧 bundle 当成已包含本次修正。

原始完整复测仍保留23/24和失败日志；本次补测后 Apple 应用有效结果为24/24（复用原23个通过项，仅补Docker），全局仍有其他未解决项，不构成发版全绿。参见 [完整复测](release-retest-20261202.md)。

[结构化回执](docker-published-port-20261202.json) 含6个完整生命周期结果、源文件/二进制身份及压缩证据 SHA。原失败、三段诊断和导入路径冲突的零执行尝试均保留在 `target/docker-published-port-fix-20261202/`。
