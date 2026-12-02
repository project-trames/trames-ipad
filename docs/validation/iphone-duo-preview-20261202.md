# iPhone and iPhone Duo simulator preview — 2026-12-02

## Scope

Built the owner's in-progress iPhone support on top of `d964b551` with Xcode
27.2 (27B52), then incorporated the requested preview feedback:

- The current compact tab title opens a text menu; the count opens card previews.
- The terminal accessory scrolls horizontally with keys at least 44 points wide;
  a fixed trailing button toggles only the system input method while retaining
  terminal focus and the shortcut strip.
- Environment settings autosave on iPhone and iPad. Changes coalesce for 300 ms;
  navigation/start actions flush pending edits. Writes preserve edits made while
  a previous save is in flight, and invalid values keep the last saved file.
- Removed the save/revert footer and the draft-navigation confirmation. TOML
  edits apply valid configurations automatically. Form and TOML keyboards have
  a dismissal button.
- Custom foreground layout uses UIKit corner-adaptive layout margins on iOS
  26+, with the existing safe-area fallback on older iOS. The accessory converts
  its frame into the terminal app window to reserve Home/corner clearance; its
  separate keyboard window can report zero safe-area insets.
- Terminal keyboard input is suspended while settings or card previews cover
  the workspace. The hosted workspace uses its actual available geometry when
  keyboard and orientation changes arrive together.

The default Wayland output scale now comes from the terminal's current window
scene instead of `UIScreen.main`. Layout changes recheck the scale, and an
unchanged scale sends no additional command. Per-window graphics scaling already
uses each canvas's current window. The existing size-class-driven layout handles
compact versus regular workspace presentations.

Guidance: [Apple: Prepare your app for iPhone Duo](https://developer.apple.com/videos/play/tech-talks/111461/)
and [Apple staff on corner-adaptive layout margins](https://developer.apple.com/forums/thread/848019).

## Build and checks

- Regenerated `Trames.xcodeproj` from `apps/ios/project.yml`.
- Refreshed generated third-party input checksums for the current working tree.
- Restaged the simulator Rust archive with `scripts/stage-ios-rust.py`; the old
  archive failed the source freshness check. Reused the checked-in/staged guest
  payloads and existing native MoltenVK build.
- Debug simulator app built successfully, finalized with
  `scripts/finalize-ios-app.py`, installed, and launched normally.
- iPhone 18 Pro, iOS 27.0: `WorkspaceTabsTests` and `TerminalViewportTests`,
  17 tests passed. `AdaptiveWorkspaceTests`, 1 test passed after correcting the
  test's assumption that metrics remain visible with the compact keyboard open.
  The UI test checks portrait → landscape → portrait, terminal/control bounds,
  and the compact tab switcher.
- Normal iPhone launch was observed in Device Hub with an Alpine shell prompt.
- `git diff --check` passed.

Local result bundles (ignored build artifacts):

- `target/iphone-duo-20261202/iphone-tests.xcresult`
- `target/iphone-duo-20261202/iphone-ui-recheck.xcresult`

## Feedback validation

- `EnvironmentAutosaveTests`, `EnvironmentConfigurationTests`, and the updated
  `TerminalViewportTests` passed in the follow-up iPhone run. The accessory swipe
  and system input-method toggle UI check also passed. That run recorded 13 passes
  and a geometry failure, subsequently addressed by giving UIKit sole ownership of container/keyboard
  insets and constraining the hosted content to its actual geometry.
- iPad Air 11-inch (M4), iOS 27.0: the configuration autosave UI test passed,
  covering resources, permissions, working directory, switching environments,
  keyboard dismissal, and persistence after relaunch.
- iPhone Duo uses the dedicated iOS 27.2 `24B91016s` runtime
  (`com.apple.CoreSimulator.SimRuntime.iOS-27-2-iPhone19-4`). The ordinary
  `24B8117` runtime cannot create a Duo. Both official runtime images were
  installed by `xcodebuild -downloadPlatform iOS -architectureVariant arm64`.
- On Duo, a normal Alpine shell stayed running through Open → Closed →
  Partially Open → Open. Compact/regular headers changed with the available
  space, and foreground controls avoided the asymmetric system area. A separate
  compact Device Hub window was left open for the Duo.
- Runtime installation interrupted a UI retry by shutting down simulators. A
  later navigation test exceeded its execution allowance while repeating system
  keyboard transitions. Geometry/navigation now run with a collapsed system
  keyboard; a separate UI test exercises the input-method toggle.
- Final Home/corner geometry regression and portrait → landscape → portrait
  text-menu/card navigation regression both passed (`final-insets.xcresult`,
  2 passes, 0 failures).
- The input-method toggle and all eight terminal viewport tests passed in
  `corners-system-keyboard.xcresult` (9 passes). The navigation case timed out
  and is recorded separately rather than counted as a product pass.

Additional local receipts:

- `target/iphone-duo-20261202/followup-iphone.xcresult`
- `target/iphone-duo-20261202/ipad-autosave.xcresult`
- `target/iphone-duo-20261202/corners-system-keyboard.xcresult`
- `target/iphone-duo-20261202/final-insets.xcresult`

This is a simulator interface preview, not a new Runtime or release acceptance
run. Shared Rust sources were not changed by this work.

## Manual preview handoff after Home-area feedback

The final shortcut row is hosted inside the app and follows the keyboard layout
guide. Only portrait iPhones reserve the bottom Home gesture region; wide phones
and iPads keep the row at the bottom. The row has no additional gray background,
and wide phones keep a small leading inset. Tapping the terminal restores the
system keyboard after the app has hidden it. Keyboard visibility uses the frame's
intersection with the app window, because an offscreen keyboard can retain a
nonzero reported height. New corner APIs are compiler-gated so older SDKs retain
the existing safe-area implementation.

The owner then requested no further agent-run tests or interface inspection.
The pending test run was stopped. The latest revision compiled successfully and
was installed and launched on the iPhone and Duo preview devices. The owner
accepted this adaptation checkpoint; no further agent-run UI checks or tests were
performed. Simulator hardware-keyboard settings can suppress the software
keyboard independently of app focus.

At the owner's request, extra simulator devices were removed, retaining the
existing Trames iPhone 18 Pro preview. Duo SDKs and simulator runtimes were kept.
