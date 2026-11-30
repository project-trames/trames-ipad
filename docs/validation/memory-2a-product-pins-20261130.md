# Memory 2A paired products — series 2026-11-30

Runtime `435b1c9b5b607d337bde39d8a0245e867559c060`. Stable private read addresses
separate from protected CPU aliases, exact-width canonical Guarded scalar reads
under original region ownership, cold hardware read-row retirement.
[Full results, misses, costs and rollback](../../runtime/docs/validation/memory-2a-20261130.md).

[Four products and iOS compilation evidence](memory-2a-product-pins-20261130/checks.json)
covers root/iPad FFI, Mac, Linux app, Android host-cost-app and iOS memory
library device/simulator. Production source identical; later fixture correction
is test-only. No app installation or physical-device performance acceptance.
Package/lockfile closure unchanged; third-party generator/check preflight retained.

B2 ReadOnly time -64.2% Apple / -66.8% Linux. Apple B3 1.353x/1.056x misses
2.8–4x, Linux 4.148x/2.513x. Native-code library 334/338, default 313/316,
three original ignores each; enabled/disabled suites pass. Six integration tests
each pass. Production strict lint passes; three existing test lint warnings are
recorded with two command-line-only exceptions, left for Track 6.

Worker-only 32B row adds 16KiB/default table; coordinator stays 24B. Linux formal
B5 full signal +20.9%, independent control +0.26% does not reproduce; cause unproved.
No new ordinary-store RMW/counter/fence/thread. Full coarse-flag migration is Track 6.
Rollback selectively reverts 2A with paired pins; no persistent data migration,
VFS deferred durability/readers remain. Next: 2B-1, then all remaining tracks.
