# iPad 1.7.0 (61) — 2026-12-04

[Release](https://github.com/project-trames/trames-ipad/releases/tag/v1.7.0) ·
[Machine-readable acceptance](release-1.7.0.json)

Runtime `a8aa43bd4bb9da3a492b46865dcc797320b33de9`; guest CLI `be4f9a7de05904092ee4284905e57a92b7816307`. This release includes
interpreter ordinary-read, admission and code-cache optimizations, iPhone/adaptive
environment UI and guest-clock pause fixes accumulated since 1.6.1. Normal workers
retain cooperative execution. No production V8 flag/default is changed.

The release pass also fixes a 20-point iPad terminal-width loss: vertical corner
adaptation keeps its top/bottom guidance, while horizontal constraints use the
system safe area. The existing resize test now verifies the full visible terminal
and the actual guest PTY across four sizes. UI drag probes target the visible
terminal rather than dropping behind the on-screen keyboard. The DEBUG acceptance
steady cursor remains steady when a guest requests another cursor style.

The musl guest Vulkan ICD failed the current-source check; the previously
unmanifested glibc ICD was also rebuilt from current sources.
The optional glibc driver now carries source/recipe/binary fingerprints, checked
before packaging. Its builder passed on Apple and Linux, and real AArch64 Linux
loaded both builds' dynamic imports. Wrong wire revision, recipe and binary hashes
are rejected; musl-only CI inputs remain supported. Verified unchanged native
MoltenVK, Mesa, audio and video payloads are reused. This does not add a new Debian
GPU application acceptance claim.

## iPad simulator acceptance

**112 unique tests passed, 0 failed, 0 skipped** on the ARM64 iPad Air 11-inch (M3),
iPadOS 27.2, Xcode 27.2. This includes 96 ordinary hosted tests, 15 UI tests and the
isolated memory probe. FUSE passed 13 original checks for each of three profiles
and 1/2/4 CPUs (117 checks). The File Provider journal check verified a 256 MiB
staged save, its checksum and retention after a failed replay.

The SDK-matched batch supplied 109 passing identities. A diagnostic interruption
stopped the menu test before the last docking test; those two passed in a scoped
run. The independent fresh-session/idle/stopped memory probe then passed. Receipts
are `ipad27-final.xcresult`, `ipad27-ui-finish.xcresult`, `ipad27-memory.xcresult`
and `effective-ipad-summary.json`. Passing identities are merged by XCTest URL,
not summed across retries. Earlier iPadOS 27.0 failures, interrupted runs and the
resize regression reproducer remain under the evidence root. The original XCTest
idle settings and all functional deadlines/assertions are retained; no private
XCTest waiting interface ships or remains in the tests. This is simulator
acceptance, not a new physical-device installation/test.

## V8 default versus --jitless

Both lanes use the same **Trames CPU interpreter**, Runtime above, Node 24.22.1,
code-server 4.141.0, four workers and hybrid musl. The ARM64 Linux VM gives workers
CPUs 0–3 and native Chromium CPUs 4–5. Each sample has a new process/user profile;
host page caches stay warm. Order: default/jitless, jitless/default, default/jitless.
`NODE_OPTIONS=--jitless` applies to guest child Nodes as well; the browser remains
native with its normal JIT. The preflight confirms guest V8 has no WebAssembly.

All six runs passed version output, HTTP readiness, actual file display, three
close/reopen cycles, and a tokenized HTTP receipt from a real guest terminal
command. Three-round medians (reopen: all nine samples per lane):

| Measurement | V8 default | V8 --jitless | jitless/default time |
|---|---:|---:|---:|
| code-server --version | 4.849 s | 4.844 s | 0.999× |
| HTTP ready | 8.736 s | 8.633 s | 0.988× |
| Page access to visible file contents | 38.360 s | 49.402 s | 1.288× |
| Reopen file (median of nine) | 0.511 s | 2.190 s | 4.288× |
| Terminal to first command receipt | 10.194 s | 6.542 s | 0.642× |

Version and HTTP readiness are effectively unchanged. Jitless makes first-file
latency **28.8% worse** and median reopen **4.29× as long**, while the first terminal
command is **35.8% faster**. This is a mixed result and does not support globally
disabling V8 JIT. The production default is retained. These are Linux performance
probes, not iPad/Safari timings. Both server and browser use the same 300-second
handshake allowance; no claim is made for the upstream default 10-second contract.

Reusable probe: `tests/performance/code-server-jitless.py`; setup/use is documented
in [the code-server guide](../guides/code-server.md). Raw records and screenshots:
`target/local-ci/io/release-1.7.0/jitless-comparison/`.

## Release artifact

`Trames-1.7.0-build61-unsigned.ipa`: **31,916,248 bytes**, SHA-256
`c551e85c2b2c8068ebe7b4f62b96ea0f0eccee5d155c9e49493b3e64ed927f86`. Main app, File Provider and Share extension all report
1.7.0 (61). The IPA contains device ARM64 executables, current notices, source-paired
ICDs and no device profiles/signatures or DEBUG acceptance fixtures. Packaging
preserves each newly built executable's code section. It requires signing before
installation. The corresponding-source asset supplies exact app/Runtime/CLI
exports, original native upstream archives, the 136 Cargo.lock registry archives,
exact Swift package exports, patches, recipes and paired build-input records.
`Sources/BUILD.json` records the final release commit and every supplied file hash.
