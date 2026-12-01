# Release QA current-state checkpoint — 2026-12-02

Owner requested one consolidated current-state commit per affected repository,
with paired Runtime pins. This archives the tested fixes and the incomplete QA
state; it is not a release approval or a final all-pass report.

| Repository | Included changes | Validation carried forward |
|---|---|---|
| Runtime | Wayland compact FD authentication; pidfd errno; LL/SC JIT correctness; bounded cache/index/link invalidation; code publication/FP ABI; live executable writes; retained devpts identity; static-musl codec metadata; zero-length fill; IPv6 echo; exec completion wakeups; per-page hardware loans; publication metadata; host exec user protocol | Apple/Linux focused regressions; JIT 164 unit + 159 differential checks; VFS regressions; original signalfd twice passed; Host 7 checks on each platform |
| iPad/main | QA automation, prctl/VFS crash coverage, pinned browser requirements, corrected native-oracle and integration fixtures, five simulator failure corrections, Runtime pairing | Five original simulator failures passed focused retest; original simulator graphics/workspace checks passed; framework synthetic tests |
| Linux | Mapping deltas, retained root versions, bounded translation working set, zeroed retirement batches, page-scoped hardware loans, sparse write-publication refresh, raw auto-memory and explicit-command login environment | 42 real KVM checks; login environment/override smoke tests; default parent/child handshake about 6.45s; browser open/reopen/disk edit passed |
| Mac | Paired Runtime; fixtures follow auto login shell, canonical network mode and foreground command API | Original controls 51 operations passed, including 64MiB binary round trips, denials, timeouts and cancellation; CLI passed earlier; complete packages retest pending |

The existing main-workspace CLI gitlink advances from `978a715` to the already
published `be4f9a7`. Its only content change is APP-STORE-EXCEPTION.md; executable
CLI source is identical. No new CLI source commit is needed. Other products keep
their existing CLI pairing.

No changes are made to Android in this checkpoint, as its testing was excluded
by the owner. trames-private contains no applicable Git repository or new work.
Finder files, build outputs, isolated stores, trace instrumentation and rejected
JIT cache/age experiments are excluded. Existing untracked Finder files are kept.

Unresolved: software-JIT code-server still exceeds the original ten-second
handshake. KVM completes that handshake but browser terminal execution still
fails. openat2 InRoot race, Mac packages/systemd followups, skipped/device items,
performance qualification and the final complete QA round remain pending. iPad
results are simulator results, not device acceptance. Whole-workspace formatting
checks also remain non-green, with formatting drift reproduced in unchanged HEAD
source; no broad formatting rewrite is included.

See [the progress record](release-qa-20261201-progress.md) and
[the original discovery report](release-qa-20261201-round1.md). Raw artifacts,
failed attempts, source-bound frozen runners and pre-integration backups remain
under the ignored target/release-qa-20261201 and target/local-ci/io directories.
