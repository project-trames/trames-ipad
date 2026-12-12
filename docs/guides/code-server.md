# code-server 开发验证（实验性记录）

## iPad 真机复验（2026-12-13）

已准备好的 Alpine 环境可在终端执行 `code-server`，再从 Trames 内置浏览器选择
`127.0.0.1:8080`。口令见用户自己的 `~/.config/code-server/config.yaml`。
保持终端运行，按 Ctrl+C 停止。首次启动、文件枚举和首次终端可能各需数十秒到数分钟。
实测在内置浏览器中编辑并保存 Python 文件，在集成终端执行后读到了两行预期输出。
Alpine Firefox 142 在同一服务上出现过内容进程 SIGSEGV，扩展功能未验收。

### 准备兼容包

[启动脚本](../../scripts/code-server-alpine.sh) 面向已准备的 ARM64 musl 目录，
脚本本身不包含 Node 和编辑器。此次使用独立 Node 24.22.1、code-server 4.141.0，
保留 Alpine 系统 Node。将专用 Node 及其配套库放在
`/opt/code-server/runtime/{bin,lib}`，npm 包目录为
`/opt/code-server/node_modules/code-server`。按下文应用父子进程握手补丁。
以 [工作台设置](../../tests/fixtures/code-server-settings.json) 为基础初始化
`/opt/code-server/data/{User,Machine}/settings.json`，此次保留终端默认 GPU 设置。
已有用户配置应保留。将启动脚本以可执行权限安装为 `/usr/local/bin/code-server`。

请在相同架构、相同 Node 头文件的 Alpine 构建机上显式重编终端模块。
此次 npm 包的 `prebuilds/linux-arm64/pty.node` 依赖 glibc 动态加载器，
导致工作台能编辑文件，但集成终端一直没有提示符。以下示例使用已经缓存的头文件。

```sh
cd /opt/code-server/node_modules/code-server/lib/vscode/node_modules/node-pty
node-gyp rebuild --nodedir="$HOME/.cache/node-gyp/$(node -p process.versions.node)"
node -e 'require("./"); console.log("node-pty loaded")'
```

分发时保留 `build/Release/pty.node`。更新模块后重新启动服务，或在命令面板执行
`Developer: Restart Pty Host` 并新建终端。启动器为子进程启用 `--jitless` 和
`VSCODE_CLI=1`，只对该进程树生效。需要 V8 JIT 时使用独立的 Trames 终端。

以下保留早期 Linux 后端的构建与探测方法。早期握手超时结果不代表上述真机复验。

## 已采用的输入

- 官方 npm `code-server@4.141.0`，内含 Code 1.141.0，要求 Node 24。
- npm 包 SHA256：`6e5ec40643fc1849838eb7ddf960230fe9fb5de49c88e1618bcde5b175860d65`。
  npm SHA512 integrity：`IvN7k2IADt6KYOifigRzzZSsjxOVZRrB92nB5nyxKIOORo5YMkKP41JFhr1l5kKvikq+eJ+1j4X0fRe/QrtWSQ==`。
- 签名 Alpine v3.24 ARM64 仓库提供 Node 24.18.1-r0、npm 11.12.1-r0
  及其依赖；在基于项目固定 Alpine 3.22.6 的专用磁盘中安装并执行成功。
  开发准备使用 apk 验签，未使用 `--allow-untrusted`。
- Node 24.18.1 headers SHA256：
  `bee7344a7fc6e3252c4822ca916a50cd6ddda9bb39374d6140a8046d9238fded`。
- `node-pty`、`@vscode/spdlog`、`@vscode/native-watchdog`、
  `@vscode/sqlite3` 从包内原始源码构建 ARM64/musl addon。
  `@parcel/watcher`、argon2 使用包内对应 musl ARM64 预编译文件。
  完整扩展集合、Kerberos、Copilot 及所有附加原生模块没有据此获得支持承诺。

官方独立 Linux ARM64 压缩包面向 glibc；本轮使用 npm/musl 路线。
原版 code-server/Code 保留 MIT 许可证及依赖各自的许可证；Trames
集成代码仍为 GPL-3.0-or-later。仓库没有加入这些第三方二进制。

## 准备包目录

在具有 Node 24 和 ARM64/musl 交叉编译器的开发宿主上，下载并验证上述
npm 包、Node headers；解包后分别安装根目录、`lib/vscode` 和
`lib/vscode/extensions` 的生产依赖。安装前禁用脚本，以免运行错误架构
的构建结果：

```sh
npm ci --omit=dev --ignore-scripts --no-audit --no-fund \
  --cpu=arm64 --os=linux --libc=musl
# lib/vscode 使用上游 postinstall 采用的 npm install：
npm install --omit=dev --ignore-scripts --no-audit --no-fund \
  --cpu=arm64 --os=linux --libc=musl
```

4.141.0 的 VS Code shrinkwrap 缺少 `tslib@2.8.1` 条目，`npm ci` 会拒绝；
本轮 `npm install` 补入该依赖。保留原始包和安装后的 shrinkwrap，
不要把这次依赖解析宣称为原始 lockfile 的完全固定重现。

对前述四个 addon 运行 host `node-gyp rebuild --arch=arm64
--nodedir=/path/to/node-v24.18.1`，将 `CC`、`CXX` 指向 ARM64/musl
编译器。开发环境的 clang 14 搭配 GCC 15 headers 时，spdlog 的构建
使用 `CXXFLAGS=-std=c++17`；没有改写 addon 算法源码。核对生成的
`.node` 为 AArch64，依赖 musl/libstdc++，不能误用 glibc 或宿主 addon。

## 可重跑的探测

先准备已装 Node 24 的专用磁盘。若测试亲和性，还需原版 util-linux
的 `/usr/bin/taskset`；Alpine minirootfs 的 BusyBox 未包含 taskset applet。
在第一次导入前应用可选补丁：

```sh
cd /path/to/prepared/code-server/package
patch --fuzz=0 -p1 < /path/to/trames/patches/code-server/4.141.0-handshake.patch
```

该补丁仅使父子进程握手超时可配置，默认仍为上游 10 秒；接受
10,000–600,000 ms 的整数。原版在本轮确实发生 10 秒握手超时。
不改变 guest 时钟、定时器或系统调用语义。使用较长超时：

```sh
CODE_SERVER_HANDSHAKE_TIMEOUT_MS=300000 \
python3 tests/integration/code-server.py \
  --store /path/to/disposable-store \
  --package /path/to/prepared/code-server/package \
  --browser
```

Code 另有浏览器端 10 秒认证消息、30 秒重连、60 秒扩展就绪等待，以及
两端 20 秒未确认消息/心跳超时，与父子进程握手独立。可在导入前执行校验字节补丁，保留上游签名校验
和未配置时的原有默认行为：

```sh
python3 scripts/patch-code-server.py /path/to/prepared/code-server/package
```

脚本校验两端原始 SHA256 和唯一字节位置，全部预检后修改，支持幂等重跑；
不提交 20 MiB 上游压缩 bundle。浏览器测试会通过 init script 把上述超时环境变量传入
`globalThis.TRAMES_REMOTE_HANDSHAKE_TIMEOUT_MS`，范围仍为 10,000–600,000 ms。
这是开发探测选项，不改变 guest 时钟，也没有省略身份认证。
`TRAMES_CODE_SERVER_IDENTITY=1` 可让测试浏览器请求未经 HTTP 压缩的资源，
用于区分静态资源压缩成本；它不是后端连接成功的证明。
`--skip-version` 可复用已经核实过的版本；`--serve-only` 会持续运行后端，
并在输出目录的 result.json 写入实际监听 URL，供独立浏览器探测连接。
这两个选项用于调试时复用后端，不能当作版本或 UI 验收通过。

只在第一次导入时传 `--package`；后续省略。npm 中的 `build/` 可能是正式
JavaScript 发布目录，不能整体排除；导入脚本保留其中的运行时文件，仅过滤
编译对象目录。漏掉 `socks/build` 等文件会导致 Agent Host 缺模块退出。

`--lean-workbench` 可应用仓库里的开发测试设置：关闭 AI、后台扩展更新和
shell integration，并向 User 和服务端 Machine 设置写入 120 秒 shell 环境解析
配置。之前仅写 User 设置的试跑仍超时，Machine 配置尚需下一轮单独验收。
不替换编辑器或终端。
脚本默认四核、总预算
3 GiB、单进程 1 GiB、项目 hybrid musl/pure 加速，启动实际 guest
Node，探测 `/healthz`，可选运行宿主 Playwright 浏览器。浏览器需要
单独安装 Playwright 和 Chromium。`--version-only` 仅测版本输出；
`--affinity 0` 是比较用的进程亲和性选项，不是修复多核准备问题的办法。

探测的无认证监听仅绑定宿主 `127.0.0.1`。实际使用保留 code-server
默认密码认证。iPad Safari 需要 Trames 持续运行；切后台会暂停 guest，
应并排显示两者。开发宿主上的浏览器测试不能代替 iPad/Safari 验收。

`--browser` 的 DOM/WebSocket 观测与真正编辑、保存、重开文件、终端
往返测试分开记录；连接尝试不能当作已连通。脚本实际执行打开、编辑、
保存和重开文件，再向 xterm 发送创建 marker 文件的命令；服务退出后通过
VFS export 校验磁盘内容，分别记录 editing_verified/terminal_verified。
开发 fixture 使用 `--disable-workspace-trust`；正常使用不必关闭工作区信任。
具体运行结果见开发验证记录。

比较 guest Node/V8 默认 JIT 与 `--jitless`（两组均使用 Trames CPU 解释器）：

```sh
python3 tests/performance/code-server-jitless.py \
  --runner /path/to/trames-run --store /path/to/disposable-store \
  --musl /path/to/hybrid/libc.so --expected-version 4.141.0 \
  --output /path/to/new-results --rounds 3 --handshake-ms 300000
```

测试通过 `NODE_OPTIONS=--jitless` 同时覆盖服务端 Node 及其子进程；宿主浏览器
保持默认设置。每组使用全新用户目录，交替执行，记录版本查询、HTTP 就绪、
首次显示真实文件内容、三次重开和终端命令 HTTP 回执。主机页缓存不清空。
只有文件和回执均通过才计入完整对照；失败原样保留。Linux 可用 `--affinity 0-3`
及 `--browser-cpus 4,5` 分开执行器和浏览器。计时期间不要并行编译或跑其他验收。
