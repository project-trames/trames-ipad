# Release QA P0：运行说明与进度

更新：2026-12-12。Windows/Mac P0 已各 14/14 通过，继续全矩阵验收。脚本已分阶段推送主线；最新结果见 [桌面全矩阵记录](release-qa-full-desktop-20261212-progress.md)。Android/iPad 实测仍暂停。

## 如何运行

从主工程 `/Users/main/dev/trames` 执行。Python 3.11+ 可直接解析 TOML；Python 3.9/3.10 还需要 tomli，截图校验需要 Pillow。依赖见 `tests/release-gate/requirements.txt`。本机已有测试虚拟环境 `target/release-qa-tools`。

只查看测试清单，不连接或操作设备：

```sh
target/release-qa-tools/bin/python scripts/run-release-gate.py --acceptance --platform macos,windows --suite cli,firefox --list
```

生成计划与报告（默认不执行）：

```sh
target/release-qa-tools/bin/python scripts/run-release-gate.py --acceptance --platform macos,windows --suite cli,firefox --targets target/release-qa-local-targets.toml --output target/release-acceptance-plan
```

实际执行指定桌面平台：

```sh
target/release-qa-tools/bin/python scripts/run-release-gate.py --acceptance --platform macos --suite cli --targets target/release-qa-local-targets.toml --execute --output target/release-acceptance-macos
target/release-qa-tools/bin/python scripts/run-release-gate.py --acceptance --platform windows --suite cli,firefox --targets target/release-qa-local-targets.toml --execute --output target/release-acceptance-windows
```

配置模型回归使用 `--suite configuration`。`--release` 会列入后续阶段及人工检查，未接入项目会明确阻塞，不会自动发布产品。旧版不带 `--acceptance` 的 release gate 入口保持原有行为。

本机 `target/release-qa-local-targets.toml` 是操作员绑定文件，不提交设备地址或个人路径。桌面绑定示例：

```toml
[targets.macdev]
platform = "macos"
kind = "desktop"
cli = "/absolute/path/Trames Dev.app/Contents/MacOS/trames-mac-run"
environment = "debian"
runtime = "/absolute/path/trames/runtime"
inspect_argv = ["/absolute/path/Trames Dev.app/Contents/MacOS/trames-mac-run", "env", "list", "--json"]
start_argv = ["/absolute/path/Trames Dev.app/Contents/MacOS/trames-mac-run", "env", "start", "debian"]
stop_argv = ["/absolute/path/Trames Dev.app/Contents/MacOS/trames-mac-run", "env", "stop", "debian"]
```

Windows 使用 `platform="windows"`、`kind="desktop"`，填写 `ssh`、远端 `python`、已安装 Dev 的 `cli`、已有 `environment`、`runtime` 和 `native_build_env`。生命周期命令采用 Windows CLI 的 `env list/start/stop` 语法。不要设置额外 TRAMES_HOME，不创建第三套安装。Firefox 截图需要同一用户处于已登录的交互桌面。

Guest 应预先准备 Python 3 和各 CLI 用例所需工具；Firefox 用例还需要 Firefox/Firefox ESR 及可用的 Wayland 呈现路径。机制不会自动联网安装软件或克隆环境，缺少依赖记为 blocked。Mac 截图需要系统录屏授权。测试会在已有环境内建立临时工作目录，并在正常收尾时恢复其运行状态。

## 判断结果

输出目录包含 `summary.json`、`summary.md` 和每轮独立的 `runs/<run-id>/`。每个用例保留结果、stdout/stderr、产物哈希；浏览器失败还保存可取得的 MOZ_LOG、进程输出与 dmesg。证据包为 `evidence.zip`，摘要位于报告中。`plan-private.json` 不收入证据包，但日志可能包含机器路径，分享前应检查。

- `passed`：实际运行且断言通过。
- `failed` / `timed_out`：用例失败或超时。
- `blocked`：缺少绑定、离线依赖或尚未接入。
- `infrastructure_error`：传输、生命周期或适配器失败，不能当作产品测试结论。
- `manual` / `skipped`：人工项目或明确不适用，不能证明通过。
- `invalidated`：执行期间测试输入发生变化，原通过结果失效。

执行模式存在未通过项目时返回非零；计划模式返回零只表示计划生成成功。单个套件通过不代表完整发布验收通过。

## 当前进度

| 项目 | 状态与证据 |
| --- | --- |
| 统一入口、共享矩阵 | 已实现初版；Runtime `tests/acceptance/release-matrix.toml` 统一定义，默认 P0、按需执行，无每日 CI 触发 |
| 五端 CLI 定义 | 复用现有 cli.json 的 12 个工作流，校验退出码、精确输出及产物 SHA-256；设备适配尚未全部验收 |
| 测试框架自测 | 新增 7 项通过；原有框架 14 项通过。这些是框架自测，不是设备验收 |
| 配置兼容 | Runtime eed1ec7d 已推送；Apple 66、Linux 66、Windows 64 项原生单测通过。普通旧字段忽略，已知非法值及宿主授权仍严格校验；不等同已安装应用升级流程验收 |
| Mac CLI 首轮 | 7 通过、5 blocked；阻塞来自 fixture 缺 bzip2/xz、Git、curl、ssh-keygen、Node。运行后环境已恢复停止 |
| Windows CLI 首轮 | 4 通过、8 blocked；其中部分为 Alpine 工具路径误判，已修正，待复验 |
| Firefox | 已实现本地 HTTP/DOM 回执、原生窗口颜色标记截图、正常退出检查及失败日志。Windows 首轮 DOM 超时；后续尝试被交互桌面适配器错误阻塞，尚无通过结论 |
| Windows 最新阻塞 | v3 在临时目录 ACL 授权失败：WORKGROUP\\a123e 无法映射 SID。需要改为可靠的当前用户 SID，再验证任务启动与清理；尚未修复 |
| Linux 产品 CLI | 通用桌面传输路径已有；尚未完成实际产品绑定及本轮 CLI 验收。Linux 配置单测已通过 |
| iPad | XCTest 薄适配器源码已写，Swift 语法检查通过；完整编译与真机验收未完成 |
| Android | CLI instrumentation 接入及真实触摸滚屏 actor 已写；本地编译被离线缺失 AGP 9.2.0 阻塞，尚无编译/设备通过结论 |
| 移动端实测 | 按所有者要求暂不测试 Android/iPad，不安装或运行设备测试 |
| 后续套件 | 重型应用、标准兼容及性能套件明确登记待接入；IME、音频体感保留人工检查 |

现有证据位于本机 `target/release-qa-mac-cli/`、`target/release-qa-windows-p0/`、`target/release-qa-windows-p0-v2/`、`target/release-qa-windows-p0-v3/`；配置兼容记录位于 Runtime `docs/validation/release-qa-configuration-20261212.md`。

## 下一步

1. 修复 Windows 当前用户 SID/交互桌面任务绑定，验证任务、截图及生命周期清理；仅重跑受影响项目。
2. 补齐可复用的离线 fixture 工具，复验 CLI 阻塞项；完成 Mac/Windows Firefox 真实像素与正常退出验收。
3. 补 Linux 产品绑定；移动端等待所有者恢复测试后，再做完整编译和设备验收。
4. 收尾操作员绑定示例、失败路径及源码审查，验证后提交自动化脚本并配对更新 Runtime pins。暂不更新 Stable。

## 适配器复验更新

2026-12-12 后续复验：Windows SID 授权已修复，使用当前登录身份 SID，不再拼接 WORKGROUP 账户名。v4 桌面传输及生命周期成功，CLI 7 passed、5 blocked（缺 fixture 工具）。v5 单独复验 Firefox 全部通过：本地 DOM/title、原生窗口三色像素、正常退出均通过；将 Marionette 请求等待上限从 5 秒调整为 30 秒后完成。失败进程采样不再因权限拒绝中断清理。

证据：`target/release-qa-windows-p0-v4/`、`target/release-qa-windows-firefox-v5/`。新增框架自测 7/7、旧框架 14/14 通过。以上替代进度表中的 Windows 历史阻塞；不代表缺工具项目或其他平台已验收。Android/iPad 仍暂停。

## 最新完整 P0 结果

后续已补齐两端 fixture 并完成 Windows/Mac 全部已接入 P0：各 14/14 通过。首次全轮发现的 Mac ICC 像素校验、Windows Cargo 工作目录问题已修复并定向复验；历史失败保留。详见 [完整实测记录及证据索引](release-qa-desktop-p0-20261212.md)。移动端继续暂停，后续阶段不计入此通过结论。

## 全矩阵与原始套件

用 `--release --list` 查看完整 suite 名称；实际全量执行加 `--release --platform macos,windows --targets ... --execute`。未绑定项目返回 blocked，不能当作已执行。标准 suite 包括 `gvisor,ltp,libc,glibc,wayland,vulkan-cts`；其他已接入项目包括图形、Cargo、数据库、Docker、Web、code-server、首启、键盘、剪贴板、生命周期与微基准。按 `--suite` 定向复验失败项，不重复已通过且源码未变的测试。

首启绑定另需真实 Dev 的 `data_root` 和 QA 产物 `recovery_directory`。所有原环境须已停止，Windows 原管理器须关闭。runner 原子备份原数据，在正常 Dev 路径验空数据 GUI，finally 恢复原配置哈希与目录身份；生成数据仅在所有权 nonce 匹配后归档清理。Windows Terminal 使用新的原生窗口，不往用户窗口加标签；Mac Terminal 自动化受电脑控制工具策略禁止，保持 blocked。此用例测试已安装应用的空数据首启，不包含安装器操作。

原始套件使用目标下的显式绑定，例如：

```toml
[targets.macdev.standards."standards.wayland"]
kind = "wayland"
cli_sha256 = "<installed CLI SHA-256>"
inventory = "/absolute/qa/wayland-inventory.json"
inventory_sha256 = "<original inventory SHA-256>"
result = "/absolute/qa/meson-logs/testlog.json"
reuse = true
result_sha256 = "<sealed result SHA-256>"
```

库存为原始 case key 数组：Wayland `[["test name"]]`，gVisor `[["suite","case"]]`。从固定上游清单保存，不删失败项；共享矩阵另核验固定选择数量。`reuse=true` 只复用明确绑定、哈希不变、产品 CLI 相同的已执行回执，报告明确注明 evidence reuse，所有失败/超时/未构建仍保留，原始 JSON 收入证据包。

新执行设 `reuse=false`，提供运行主机上的完整 `argv` 数组、`cwd`、`log_directory`、`result`，不需要预先知道新结果的 `result_sha256`。原始 harness 必须负责现有 Dev 的启停与清理；不使用旧的 registry 克隆脚本。桌面 gVisor 入口为 `scripts/release_qa/gvisor-desktop.py`；LTP/libc-test 收集器为 `scripts/release_qa/standards_run.py`。结果依据原始断言：libc-test runtest 退出码、glibc 新生成的 `.test-result`、CTS QPA、Wayland Meson JSON；命令退出零不保证子项通过。

微基准保留工具版本/ELF 哈希、固定工作量与 CPU/内存 stdout。没有同 cohort 历史或宿主对照时，只记录新基线，不宣称没有性能回退。
## 桌面版本核对与升级复验

在 Mac 和 Windows 各自的目标表内设置 `expected_runtime` 为对应产品 runtime-version.json 的完整 40 位提交号。Mac 使用 CLI 版本输出，Windows 校验安装收据内的 CLI SHA-256 和构建版本。不匹配会在启动环境前中止。省略此项的旧绑定不会检查版本。

升级目标另需 `stable_cli`、`data_root` 和 `recovery_directory`。仅在 Dev 全部环境已停止且无人操作时运行。关闭 Windows Dev 管理器。测试会暂时移走原 Dev 目录，使用真实 Stable CLI 在同一路径创建测试数据，原生界面启动验证后恢复并核对原目录。若执行意外中断，先检查 recovery_directory 中 restore-*.json 的恢复阶段和备份路径。

```sh
target/release-qa-tools/bin/python scripts/run-release-gate.py --acceptance --platform macos,windows --suite cli,upgrade --targets target/qa-pinned.toml --execute --output target/qa-upgrade-check
```
