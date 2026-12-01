# iPad idle CPU after closing the first terminal — 2026-12-02

The owner reported sustained 100% app CPU after Firefox and other guest applications exited, with other environments idle, and confirmed closing the earliest terminal. The status bar samples whole-app getrusage every two seconds; 100% represents one host core.

## Cause and correction

The original primary console is disabled for input in multiple-terminal mode; actual input belongs to each live PTY master. Removing terminal channel 1 made its legacy console poll return HUP (16), while its read continued returning EAGAIN (11). The embedding terminal adapter interpreted this permanent readiness as a reason to wake itself on every wait iteration.

The FFI console now reports no input readiness for the disabled transport, independently of whether channel 1 exists. Output to a removed primary channel remains writable because its writer already accepts and discards those bytes. Single-terminal input semantics and independent PTY subscriptions remain unchanged. No retry timer, sleep, additional thread or global lock is added.

## Evidence

Receipts: `target/ping-repro-20261202/` (ignored local artifacts).

- Actual physical iPad Air M3, Trames PID 1495: a 13.020-second Time Profiler trace sampled 12.741 seconds in `trames-local`, versus 11ms in the main thread and 1ms in Wayland. The hot path was terminal `host_interest` → HostWake/HostEvents notification → sendto, inside `wait_source`; not guest CPU interpretation or rendering. Inputs: `ipad-idle-system-cpu.trace`, exported `ipad-idle-samples.xml`, summarized `ipad-cpu-hotspots.json`.
- The new console regression failed before correction (HUP 16 versus expected no readiness). The original production FFI library independently reproduced 99.75% and 99.82% host CPU after closing the first PTY (`idle-primary-before.log`, `idle-primary-integration-before.log`).
- The same original BusyBox multi-terminal integration using the corrected production library passed all PTY lifecycle, shared state, resize, Ctrl+C, backpressure, close/exit/reopen and cancellation checks. Two idle host CPU intervals measured 0.00170% and 0.00120%; input successfully woke the runtime afterward (`idle-primary-integration-after.log`).
- Apple FFI: 32 tests passed with the existing local optional-feature working configuration; all 36 passed with its Android feature enabled, equivalent to the published main source's previously unconditional code. Linux FFI: 36 passed using only this fix applied to clean published source, excluding other local owner changes (`idle-ffi-apple-regressions.log`, `idle-ffi-apple-published-features.log`, `idle-ffi-linux-final.log`).
- iPad Air M4 simulator: the existing three-terminal workspace/Bridge/pause/resume/close/reopen acceptance passed with added whole-app getrusage samples of 1.06% and 2.79%, and input after idle (`ipad-idle-primary-retry.xcresult`, `ipad-idle-primary-retry.log`). The first extended test measured 1.30%/1.26% but its added command was contaminated by synthetic viewport cursor-position replies; the retry begins that command on a fresh line. Production code did not change between these runs.

The physical device supplied the before-fix trace and has not been restarted, replaced or updated by this validation. Simulator/host after-fix measurements do not substitute for physical-device acceptance. The unrelated pre-existing Android/UI edits remain outside this commit. The focused ping and vkmark fixes are documented in `runtime/docs/validation/ping-mailbox-20261202.md`; this is not the deferred final full release QA round.
