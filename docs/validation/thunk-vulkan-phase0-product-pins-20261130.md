# Thunk / Vulkan Phase 0: paired products — 2026-11-30

All four products pair Runtime `c6f77a7c`. The [Runtime receipt](../../runtime/docs/validation/thunk-vulkan-phase0-20261130.md)
records implementation, options, Apple/Linux tests, actual native GPU and TSan
acceptance, four-cycle timing, cache memory overhead and remaining coverage.
Native entry improves 1.849x Apple / 2.400x Linux VM; smaller property / Context
regressions and variance remain recorded. No overall graphics gain is claimed.

Locked release checks pass for iPad FFI, Mac and Linux products and the Android
host-app example. [Check logs](thunk-vulkan-phase0-product-pins-20261130/checks.json)
identify the inputs. Device and simulator Rust targets also pass. New guest ICD
source, negotiated reset bit 8 and bounded reset chunks are rebuilt as AArch64
musl against the verified original Alpine libc; source / binary manifest checks
pass. Existing guests and hosts keep their original single-reset wire behavior.
Host process and original guest process options are documented separately.

No app installation, public release, KVM/hardware product acceptance or new
end-to-end graphics benchmark is claimed. Unchanged interpreter, JIT, network
and application acceptance is reused. The unrelated CLI checkout and external
Finder metadata remain untouched. Continue with coherent-memory Phase 1.
