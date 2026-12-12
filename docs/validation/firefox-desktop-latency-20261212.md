# Firefox 桌面启动耗时分析（2026-12-12）

## 结论与口径

基线为 Runtime d680a1b8，Windows Dev 369159c，Mac Dev adb491d。Windows 为 i7-12700K、WHPX、Alpine、Firefox 142。Mac 为 Apple M6、HVF、Debian、Firefox 153。均使用现有 Dev 数据、全部核心、自动内存。每次启动均为独立进程。除复用对照外均使用新的测试配置目录。未清空系统文件缓存。页面在来宾回环地址提供，测试内容不依赖公网。

Firefox 本身启动慢，自动化又增加了等待。不能将工作台用例总时间当成浏览器启动时间。首次 GET 是请求抵达本地测试服务的时间。页面就绪要求 load、两次 requestAnimationFrame、DOM、画布像素、标题及随机令牌校验通过。截图确认在此之后。该指标不能代替第一帧出现时间。两台机器的处理器、图形后端、发行版、浏览器版本不同，差距不能全算给 WHPX。

## 统一入口正式复验

新增的 browser_elapsed_seconds 使用来宾单调时钟，在启动进程前开始计时。每个里程碑只保留首次时间，测试失败仍返回已完成的阶段。原断言和超时不变。真实页面和窗口像素、干净退出均通过。

| 从启动开始的累计秒数 | Mac | Windows |
|---|---:|---:|
| 首次 GET | 2.651 | 9.810 |
| 页面就绪 | 3.738 | 12.957 |
| 宿主截图确认 | 5.002 | 15.964 |
| Marionette 已连接 | 5.007 | 16.006 |
| 控制会话就绪 | 6.499 | 35.485 |
| 退出 | 7.583 | 39.550 |

页面就绪慢 9.219 秒，其中 7.159 秒出现在首次 GET 前。创建控制会话另外耗时 1.492 和 19.479 秒。普通用户打开 Firefox 不经过这一段测试命令。实测目录为 target/fxgate-{mac,win}-firefox。

### Windows Debian ESR 对照

同一 Windows Dev 上的 Debian cts 使用 systemd。首次 GET 为 17.883 秒，页面就绪 31.793 秒，截图确认 34.919 秒，Marionette 连接建立 43.131 秒。随后 NewSession 在原 30 秒响应期限内未返回，工作负载总计 73.650 秒。页面本身也慢，超时发生在自动化阶段。当前未证明发行版差异、ESR 版本或图形驱动单独造成额外延迟。这轮没有进入 code-server，不能把此前的导航超时标为已解决。执行后已逐字节恢复原配置。见 target/fxgate-win-debian。

## 分离变量

单位为秒，单次诊断。时间从创建 Firefox 进程前算起。表中最后一列只计算 Marionette 握手结束到 NewSession 返回的时间。无窗口实验不做宿主像素验收。

| 条件 | 首次 GET | 页面就绪 | 建立控制会话 |
|---|---:|---:|---:|
| Mac 有窗口 | 2.655 | 3.810 | 1.699 |
| Windows 有窗口 | 9.819 | 13.618 | 16.907 |
| Windows 减少后台联网探测 | 9.936 | 12.613 | 21.084 |
| Windows 无窗口 | 6.095 | 6.913 | 2.619 |
| Windows 无窗口且减少联网探测 | 6.258 | 7.195 | 2.727 |
| Windows 请求软件渲染 | 11.143 | 27.578 | 总预算 145 秒内未完成 |
| Mac 无窗口且减少联网探测 | 2.470 | 3.242 | 1.418 |

请求软件渲染时设置 LIBGL_ALWAYS_SOFTWARE 和 MOZ_WEBRENDER_SOFTWARE，Firefox 报 EGL 初始化失败。该行只能说明这个配置没有改善耗时。无窗口模式同时改变合成、显示、输入和进程行为，不能把差值全归到 GPU。第一次有窗口对照在建立控制会话之后还重新导航到同一页，Windows 导航命令返回只用了 0.62 秒，未重现 Debian ESR 工作台的超时。

同一个临时配置目录内，正常退出再启动。Windows 页面就绪 13.585 → 11.363，Mac 3.831 → 3.034。Windows 再次启动的首次 GET 仍在 9.601 秒。证据为 target/fx-{mac1,win1,win2,macpair,winpair}。诊断用的额外时间记录和无窗口变体不计入正式验收。

## Windows CPU 采样与累计计时

两次 10 秒 ETW 在独立运行中采集，窗口有重叠。根据主机采集时钟、Marionette 停止监听时间和 quit_requested 估计，第二次约在启动后 2–12 秒，第一次约 8–18 秒。两次都只分析 Trames 进程，事件丢失计数为 0。分析器仅保留最常见的 120 条采样栈，因此以下比例是占所有 CPU 样本的下界，不能解读为墙钟时间或可直接节约的时间。

| 时段 | 总样本 | 包含 mark_hardware_write_word | 下界 |
|---|---:|---:|---:|
| 启动早期至首次请求后，fx-etw2 | 14,027 | 2,099 | 14.96% |
| 覆盖首个页面请求、就绪和截图阶段，fx-etw1 | 15,784 | 4,878 | 30.90% |

调用链从 WHPX Executor::run_memory 经 SharedSpace::publish、HardwareWrites::publish 到 View::mark_hardware_write_word。在需要交还执行权的退出点，当前地址空间里需要发布的可写绑定按位图逐页遍历。每页检查权限、置脏、递增版本，可执行映射还有代码代次更新。多次退出会重复访问同一批页，即使应用在两次退出之间没有改动它们。私有普通内存可以只标记地址空间。HVF 也使用同一个发布器。

另一次独立诊断只启用 TRAMES_WHPX_PROFILE，未同时开 ETW。前 37.09 秒覆盖有窗口运行，发布 255,892 次，累计 12.76 线程秒。WHP 设置寄存器 1.69 秒、读取约 0.01 秒。随后的无窗口阶段至 51.49 秒，发布又调用约 16.6 万次，累计只增加 0.34 秒。这里有启动和两轮间的少量准备成本。计时跨线程、部分嵌套，不可相加。带计数的有窗口页面在 13.316 秒就绪。正式测量关闭两类采集。证据为 target/fx-etw{1,2}.json、target/fx-whpx.jsonl、target/fx-winprofile1。


## 排除浏览器后的因果对照

用相同 C 源码在两端来宾分别编译。触碰指定页数后不再写入测试映射，计时 2,000 次真实 getpid 系统调用。第一批预热，随后取三批中位数。单位为微秒每次，包含循环开销。测试编译器、宿主和 ISA 不同，只在各自平台内比较同一负载的映射变化。三批样本不足以判断尾延迟。

| 已写过的 4 KiB 页 | Mac 私有 | Mac 共享 memfd | Windows 私有 | Windows 共享 memfd |
|---:|---:|---:|---:|---:|
| 1 | 0.920 | 0.928 | 6.433 | 7.688 |
| 256 | 0.923 | 1.603 | 6.390 | 7.906 |
| 1,024 | 0.922 | 4.235 | 6.519 | 13.251 |
| 4,096 | 0.919 | 14.888 | 6.776 | 51.895 |
| 解映射后重新测 1 页 | 0.920 | — | 6.496 | — |

原始结果为 target/fx-scan-{mac,win}.log。4096 页对应 16 MiB，私有页数增加没有出现对应量级的退化。两端的共享页都会放大开销。解除共享映射后成本回落，说明当前可写共享集合本身就足以让无关系统调用显著变慢。这与 Firefox 采样一致，不能据此推算 Firefox 实际使用了 4096 个此类页，也不能断言这一项解释所有差距。后续见[共享可写页发布改造](../roadmap/hardware-write-publication-20261212.md)。

## 工作台及测试通道

首次带计时的 Windows 工作台在 13.527 秒已有页面回执，14.075 秒就报告缺失截图确认，远早于截图等待期限。测试进程已经退出，宿主仍在等空闲 shell。核对测试进程身份后手动终止该 shell，记录为基础设施失败。原始输出见 target/fxgate-win-code-server 的 transport-stdout.log。未把退出码 143 归因于 Firefox。

引导脚本与 Python 回执共用标准输入。原先 Python 命令后仍有多行清理命令，管道分段可能使其进入协议读取端。本次未直接捕获误读的原始内容。现在 shell 在启动 Python 前先解析完整命令组并保留退出码。分段输入、回执、退出码、清理、超时保留时间点及其他框架测试共 25/25。Android 批量命令使用显式的同 shell 返回分支，仅在本地做脚本行为测试。

修正后，target/fxgate-{mac,win}2-code-server 的工作台六项断言均通过。Mac 页面就绪 3.960 秒、整个任务 26.42 秒。Windows Alpine 页面就绪 12.323 秒、整个任务 114.10 秒。两端 CLI 各 12/12。这里只变更测试记录与通道，未修改生产代码，不能将与历史总时间的差值算成提速。

## 复现

统一入口分别选用 firefox 和 code-server 套件，按对应产品当前安装填写 expected_runtime。结果位于各用例 result.json 的 browser_elapsed_seconds，缺失的里程碑表示没有收到确认。以下脚本在具备 C 编译器的 Linux 来宾运行。每行最后一个数值为微秒每次调用。

```sh
set -eu
d=$(mktemp -d)
cd "$d"
trap 'rm -f bench.c bench; cd /; rmdir "$d"' EXIT
cat >bench.c <<'C'
#define _GNU_SOURCE
#include <sys/mman.h>
#include <sys/syscall.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
#include <time.h>
#include <stdint.h>
static uint64_t now(void) {
    struct timespec t;
    if(clock_gettime(CLOCK_MONOTONIC,&t)) abort();
    return (uint64_t)t.tv_sec*1000000000+t.tv_nsec;
}
static void probe(int shared,int pages) {
    int fd=-1;
    size_t n=4096UL*pages;
    if(shared){fd=memfd_create("qa-dirty",0); if(fd<0||ftruncate(fd,n)) abort();}
    volatile char *p=mmap(NULL,n,PROT_READ|PROT_WRITE,shared?MAP_SHARED:MAP_PRIVATE|MAP_ANONYMOUS,fd,0);
    if(p==MAP_FAILED) abort();
    for(size_t i=0;i<n;i+=4096)p[i]=1;
    long pid=syscall(SYS_getpid);
    for(int r=0;r<4;r++){
        uint64_t a=now();
        for(int i=0;i<2000;i++)if(syscall(SYS_getpid)!=pid)abort();
        uint64_t z=now();
        if(r)printf("%s %d %.3f\n",shared?"memfd":"private",pages,(z-a)/2000000.);
    }
    fflush(stdout);
    if(munmap((void*)p,n))abort();
    if(fd>=0) close(fd);
}
int main(void){
    for(int p=1;p<=4096;p*=4)if(p==1||p>=256){probe(0,p);probe(1,p);}
    probe(0,1);
    return 0;
}
C
cc -O2 bench.c -o bench
./bench
```
