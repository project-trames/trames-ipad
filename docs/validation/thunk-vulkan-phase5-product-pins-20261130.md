# Thunk / Vulkan Phase 5 product pins — 2026-11-30

Runtime `20cb7ed2acd38a09388eb8df28c36db4052b27bd` adds default-on environment `native_stub_fusion`: reached interpreter
MOV-prefix fusion, software native RET completion and synchronous worker-fragment
Registry/Vulkan calls. iPad FFI applies the environment flag and Android includes
it in ExecutionOptions. Hardware CPU backends keep their existing hooks. All four
products advance together to the validated Runtime commit.

Locked release FFI, Mac, Linux and Android host-product checks pass. iOS device
and simulator shared CPU/session checks pass with explicit target SDKROOT. Source
changes confined to test timing/fixtures reuse product checks of identical
production code. The CLI checkout `be4f9a7d` supplied the tested runner; its
unrelated root gitlink change is deliberately excluded from this delivery.

Validation, measured improvements and remaining JIT fusion/performance limits:
[Runtime phase receipt](../../runtime/docs/validation/thunk-vulkan-phase5-20261130.md).
Compressed product logs and checksums are in the adjacent receipt directory.
