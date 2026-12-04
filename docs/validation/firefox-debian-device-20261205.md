# Debian Firefox recovery on physical iPad — 2026-12-05

Firefox ESR 153.8.0 could no longer start after visiting YouTube; it opened its
Crash Reporter. The original Debian installation and Firefox profile were kept.

## Diagnosis and fix

A diagnostic build exported the existing Firefox minidumps without changing
Debian files. A live reproduction then recorded an unsupported zero instruction
at the same PC where the new dump contained a valid generated ARM64 instruction.
A focused W^X regression reproduced the same stale decode failure independently.

Runtime `2ea87d63` fixes both private-page invalidation and the shared decoded-page
publication key across RX → RW → RX edits. It keeps lazy sharing, zero-copy
reads and ordinary-store version elision. Firefox JavaScript JIT stays enabled;
no browser preference, cache reset or profile replacement was used.

[Runtime mechanism and tests](../../runtime/docs/validation/interpreter-wx-cache-20261205.md)
records Apple/Linux interpreter and memory suites, strict Clippy and iOS Rust
archive validation.

## Device acceptance

Device: iPad Air 11-inch (M3), iPadOS 27.2.1, existing Debian environment.
The app-level diagnostic build and final Release app link the same fixed Rust
archive; temporary Swift diagnostic launch paths were removed before packaging
the final app.

- `firefox about:blank`: original profile opened a Mozilla Firefox window by the
  40-second observation and remained running through 70 seconds. The unfixed
  build had reproduced SIGILL after approximately 30 seconds.
- Restarted the app/environment and ran `firefox https://www.youtube.com` using
  the original profile: the window title became “YouTube — Mozilla Firefox” by
  60 seconds and remained present through the complete 120-second observation,
  with no Crash Reporter. This verifies page opening, not long video playback.

- After the YouTube run, restarted again and reopened Firefox with the same
  profile. Its window opened by 40 seconds and was still present at 50 seconds,
  without a Crash Reporter.

The local diagnostic logs and raw crash files are in the ignored
`target/firefox-debian-20261204/` directory and are not published.

## Delivery and cleanup

The repair build is 1.7.0 (62), separate from the published 1.7.0 (61) release.
The production executable contains neither temporary Firefox diagnostic launch
argument. App Group and application identifiers are preserved for an in-place
installation. Deep/strict code-signature verification passed using the system
signing service. CoreDevice installed the Release app in place and successfully
launched it normally, with no diagnostic launch argument.

Only rebuildable host caches were cleaned: old simulator Rust build intermediates
and the obsolete iPadOS 27.0.1 device-symbol cache. Guest files, Firefox profile,
release artifacts and current device build inputs were retained. About 9 GiB
remained available after the final build.
