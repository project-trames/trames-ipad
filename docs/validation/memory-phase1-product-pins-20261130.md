# Memory Phase 1 product pins — 2026-11-30

All products advance together to the shared Runtime's 16KiB anonymous-window and
bounded direct-page implementation. No product CPU selection changes. Cold host
switches TRAMES_MEMORY_ANONYMOUS_WINDOWS and TRAMES_MEMORY_DIRECT_EXPORTS are
default on; their process scope and legacy rollback are documented in Runtime.

Locked FFI/Mac/Linux/Android checks and iOS device/simulator CPU/memory checks
pass. Explicit target SDKROOT preserves the correct Apple SDK. Shared memory/
interpreter/native-JIT suites, default-build raw-copy regression and Clippy pass.
Measured Apple export/coalescing gain, scalar miss regression and physical-window
costs are retained in [the Runtime receipt](../../runtime/docs/validation/memory-phase1-20261130.md).
Unrelated CLI changes and Finder files remain excluded.

Runtime: `1513707d47cfbf66910f0cd43cc1ea44d23b10cd`.
