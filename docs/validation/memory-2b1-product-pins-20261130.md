# Memory 2B-1 paired products — series 2026-11-30

Runtime `ebe25ee0fdf9081546eb716743c8d9fcba5fc113`. Original complete idle
admission selects one immutable stripe domain on reached private writable RAM;
CPU/native/JIT/callback/atomic/hardware-boundary access uses the same words.
16B guards record their backend in spare pointer bits; metadata selection stays
away from the contended word. [Full evidence and misses](../../runtime/docs/validation/memory-2b1-20261130.md).

[Final four-product/iOS build evidence](memory-2b1-product-pins-20261130/checks.json)
covers root/iPad FFI, Mac, Linux app, Android host-cost-app and iOS memory device/
simulator. Final v3 production layout. No app install or physical-device timing.
Dependencies/lockfile closure unchanged, notices checks retained.

Admitted B4 two/four workers 6.114x/8.617x Apple and 4.827x/7.493x Linux;
four-worker aggregate scaling 1.632x/1.634x. **Original unadmitted B4 remains a
miss**. B2/B3/legacy B4 retain documented 4–11% negatives. All 224 earlier-source
samples, including the ~2x Apple regression, remain alongside 112 final samples.
Header +8B each allocated page, enabled table +1024B/page; no new ordinary-store
counter/fence/thread. Unleased zero-RMW and atomic/reference audit remain 2B-2.

Native memory 340/344, default 317/320 (three ignores); real Linux JIT 138 (four
ignores), final TSan parallel 97/109 (one ignore). Production strict lint passes;
known test-lint exceptions remain explicit. Transient Rust SharedNativePage adds
optional stripes metadata; all paired products rebuild with the matching pin.
No guest data-format migration. Selective rollback pairs Runtime/product pins,
keeps 2A and VFS deferred policy/readers. Coarse flag migration remains Track 6.
