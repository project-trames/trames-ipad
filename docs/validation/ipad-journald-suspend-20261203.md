# iPad guest suspend and the journald watchdog

The iPad background policy calls `trames_session_pause` for the local environment. Previously Linux tasks stopped executing while their monotonic clock and watchdog deadline continued to advance. On resume PID 1 could expire the watchdog before journald had an opportunity to send its next heartbeat.

The FFI now records suspension on the session clock at the pause call. Forked tasks, the syscall clock reader and live vDSO pages share that clock. A monotonic timer retains its deadline in guest time. When the session resumes, the scheduler computes the corresponding host deadline again. Realtime and boottime keep their own time sources.

## Debian systemd

The test used the macOS arm64 build of the iPad production FFI and a disposable Debian 13 environment. The long case paused the guest through the FFI and stopped the test host process for 193 seconds with SIGSTOP. A separate process sent SIGCONT and the test resumed the guest through the FFI. Both 3-second timerfds were armed before the pause.

With the original implementation and Debian's 3-minute watchdog, both clocks advanced by 193.130 seconds, both timerfds expired, and journald changed from PID 128 to PID 134. Its restart count increased from zero to one.

With the fixed release build, the same pause lasted 193.133 seconds. The guest monotonic clock advanced 0.015 seconds and boottime advanced 193.122 seconds. The nonblocking reads recorded zero monotonic expirations and one boottime expiration. Journald kept PID 122, its restart count stayed at zero, and its watchdog heartbeat timestamp advanced from 39,815,098 to 144,277,544 microseconds after resume. Four shorter pauses (6 to 9 seconds) also preserved the service. When only journald was stopped under a 4-second watchdog, systemd replaced PID 79 with PID 99 and the restart count increased from zero to one.

The integration test in `tests/integration/ipad-environments.py` also runs a short watchdog check in its disposable systemd store. It requires the same journald PID and a fresh heartbeat after a whole-guest pause exceeding the watchdog interval. It then stops journald alone and requires systemd to restart it.

## Ordinary shell application

Three threads in a dynamically linked AArch64 Linux program called glibc nanosleep, epoll_wait and a timed futex wait with 3-second deadlines. A 6-second session pause started after all three threads signalled readiness. They finished about 3 seconds after resume with guest elapsed times of 3.002, 3.001 and 3.001 seconds respectively. Across the pause, the libc monotonic clock advanced 7 ms, boottime and realtime advanced 6.012 seconds, and the libc monotonic reading and a direct clock_gettime syscall differed by 13 microseconds.

## Build coverage

The shared, VFS, Linux syscall and kernel library suites passed on macOS arm64 and Linux arm64 with 2,056 passes and three ignored tests per host. The iPad FFI passed the arm64 iOS target compile check. Targeted interpreter conformance tests for futexes, clocks, sleep, epoll and timerfd passed. The integration runs used the macOS host. A physical iPad lock-screen cycle and io_uring-specific timeouts were outside this validation.
