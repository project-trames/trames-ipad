# Cached interpreter extensions: paired products — 2026-11-30

All four products pair Runtime `b96d04c7`. The [Runtime receipt](../../runtime/docs/validation/interpreter-cached-extensions-20261130.md)
records default-on `interpreter_cached_extensions`, correctness/assembly checks,
matched gzip improvement, micro regressions and remaining full-suite goals.

iPad manifest loading and Android execution options wire the saved flag. Locked
iPad FFI and Mac checks pass; Linux AArch64 release product check passes. The
Android interpreter host harness builds and completes the matched gzip cohort;
shared iOS/Android target checks cover the new CPU/compute interfaces. Existing
hard-quota and perf-source integration passes are reused because their code is
unchanged. No device install or public app release is claimed.

[Build evidence](interpreter-phase3-product-pins-20261130/checks.json) records
logs and hashes. Unrelated iPad CLI work remains untouched. The ordered task
continues with interpreter Phase 4.
