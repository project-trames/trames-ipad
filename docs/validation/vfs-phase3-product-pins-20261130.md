# VFS Phase 3 paired products — series 2026-11-30

Runtime `0b7c1d8f2dff79aef466a84afbd2d7f5dcb0a405`. Pair iPad/root, Mac, Linux and Android with the same accepted
read-buffer/ready-completion implementation and fixed pread original-OFD lifetime.
[Final build/type evidence](vfs-phase3-product-pins-20261130/checks.json) covers
FFI, Mac, Linux product, Android host-cost-app and iOS VFS device/simulator.
Unchanged Swift reader evidence is reused. No package/lockfile closure change,
app installation, physical-device acceptance or publication.

[All results, failures, costs and rollback](../../runtime/docs/validation/vfs-phase3-20261130.md):
1.5x small-I/O target missed. Direct read 1.072x Apple / 1.025x Linux; pread
1.012x / 0.998x. Output recycling removes one allocation/4096 requested bytes/op,
inline ordinary position removes another allocation/16B; remaining page-cache
fills mean approximately 1.5 allocations/op. Worker retention is bounded at
64KiB additional scratch, separately from active pending output memory.

Apple VFS 1323 pass / 2 original ignored; Linux full final run has 1331 pass,
one store-reopen EBUSY and 2 ignored, then the unchanged failed item and ten
fresh same-ELF controls pass. Cause unproved, retained at track boundary. Both
final direct suites 410 pass / 1 ignored; disabled recycling read/buffer tests
and strict lint pass. Do not relabel Linux as a clean final full-suite process.
Formal Apple M4 -7.0% does not reproduce in isolated four-pair control (1.044x);
formal Apple private stat -3.2% remains recorded. Optimization stays enabled.

No disk-format change. Selective source rollback keeps deferred ordinary
persistence and compatible readers. Current flag disables recycling, not every
inline completion change; broader configuration migration remains Track 6.
Later Phase-4 body movement was not compiled into these checked products.
