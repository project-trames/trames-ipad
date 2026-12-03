#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
if [[ $(uname -s) != Darwin ]]; then
  echo 'iOS linking requires macOS with Xcode and the Apple SDK.' >&2
  exit 1
fi
platform=${1:-simulator}
export IPHONEOS_DEPLOYMENT_TARGET=17.0
case "$platform" in
  simulator) rust_target=aarch64-apple-ios-sim; sdk=iphonesimulator; configuration=Debug; destination='generic/platform=iOS Simulator' ;;
  device) rust_target=aarch64-apple-ios; sdk=iphoneos; configuration=Release; destination='generic/platform=iOS' ;;
  *) echo 'usage: scripts/build-ios.sh [simulator|device]' >&2; exit 2 ;;
esac
# The guest ELF is data, built by the Linux prerequisite job, never linked by Xcode.
[[ -f target/musl-hybrid/libc.so && -f target/musl-hybrid/manifest.json ]]
mkdir -p apps/ios/Trames/GuestMusl
cp target/musl-hybrid/libc.so target/musl-hybrid/manifest.json target/musl-hybrid/musl-COPYRIGHT.txt target/musl-hybrid/GPL-3.0.txt apps/ios/Trames/GuestMusl/
# Precompiled guest code and a pinned cold-install recipe only; no AOSP tree,
# original Android image download, host JIT or runtime symbol interposition.
python3 scripts/build-bionic-hybrid.py
mkdir -p apps/ios/Trames/GuestBionic
cp target/bionic-hybrid/manifest.json target/bionic-hybrid/bionic-nativecall.bin target/bionic-hybrid/GPL-3.0.txt apps/ios/Trames/GuestBionic/
python3 scripts/build-glibc-hybrid.py
mkdir -p apps/ios/Trames/GuestGlibc
cp target/glibc-hybrid/bundle/manifest.json target/glibc-hybrid/bundle/glibc-nativecall.bin target/glibc-hybrid/bundle/GPL-3.0.txt apps/ios/Trames/GuestGlibc/
[[ -f target/vulkan-guest/libtrames_vulkan_icd.so && -f target/vulkan-guest/manifest.json ]]
python3 scripts/check-guest-vulkan.py
mkdir -p apps/ios/Trames/GuestVulkan
cp target/vulkan-guest/libtrames_vulkan_icd.so target/vulkan-guest/manifest.json target/vulkan-guest/GPL-3.0.txt apps/ios/Trames/GuestVulkan/
if [[ -f target/vulkan-guest-glibc/libtrames_vulkan_icd_glibc.so ]]; then
  # Reuse the prerequisite's paired payload; the resource checker below rejects
  # stale sources or mismatched binaries before Xcode can package the app.
  cp target/vulkan-guest-glibc/libtrames_vulkan_icd_glibc.so target/vulkan-guest-glibc/glibc-manifest.json apps/ios/Trames/GuestVulkan/
fi
cp target/vulkan-guest/trames-xwayland target/vulkan-guest/launcher-manifest.json apps/ios/Trames/GuestVulkan/
python3 scripts/check-ios-guest.py target/vulkan-guest
cp target/vulkan-guest/libEGL.so.1 target/vulkan-guest/libgallium-25.1.9.so target/vulkan-guest/egl-manifest.json apps/ios/Trames/GuestVulkan/
if [[ -f target/vulkan-guest/Xwayland-native ]]; then
  cp target/vulkan-guest/Xwayland-native target/vulkan-guest/xwayland-native-manifest.json apps/ios/Trames/GuestVulkan/
fi
cp -R target/vulkan-guest/acceptance apps/ios/Trames/GuestVulkan/
cp -R target/vulkan-guest/wayland-acceptance apps/ios/Trames/GuestVulkan/
if [[ -d target/vulkan-guest/Notices ]]; then cp -R target/vulkan-guest/Notices apps/ios/Trames/GuestVulkan/; fi
python3 scripts/check-ios-guest.py target/vulkan-guest --video-dir target/vulkan-guest/Video
mkdir -p apps/ios/Trames/GuestVideo
cp -R target/vulkan-guest/Video/. apps/ios/Trames/GuestVideo/
python3 scripts/check-ios-guest.py --video-dir apps/ios/Trames/GuestVideo --glibc-dir apps/ios/Trames/GuestGlibc
python3 - <<'PYCODE'
import hashlib,json,pathlib
p=pathlib.Path('apps/ios/Trames/GuestVulkan');m=json.loads((p/'manifest.json').read_text());assert hashlib.sha256((p/'libtrames_vulkan_icd.so').read_bytes()).hexdigest()==m['icd_sha256']
if (p/'libEGL.so.1').exists():
    e=json.loads((p/'egl-manifest.json').read_text());assert hashlib.sha256((p/'libEGL.so.1').read_bytes()).hexdigest()==e['egl_sha256']
if (p/'Xwayland-native').exists():
    x=json.loads((p/'xwayland-native-manifest.json').read_text());assert hashlib.sha256((p/'Xwayland-native').read_bytes()).hexdigest()==x['executable_sha256']
PYCODE
python3 scripts/prepare-vulkan.py --apple --source-build
case "$platform" in
  device) native_platform=ios ;;
  simulator) native_platform=ios-simulator ;;
esac
native_moltenvk_dir="$(python3 scripts/build-moltenvk.py --platform "$native_platform" --arch arm64)"
export TRAMES_MOLTENVK_STATIC_DIR="$native_moltenvk_dir"
python3 - <<'PYCODE'
import hashlib,json,pathlib
p=pathlib.Path('apps/ios/Trames/GuestMusl');m=json.loads((p/'manifest.json').read_text());assert hashlib.sha256((p/'libc.so').read_bytes()).hexdigest()==m['libc_sha256']
PYCODE
rustup target add "$rust_target"
# Keep only the static archive in the app linker search directory. Cargo also
# produces a host-style dylib, which must never become an unembedded dependency.
python3 scripts/stage-ios-rust.py "$rust_target" "$native_moltenvk_dir"
export TRAMES_RUST_LIB_DIR="$PWD/target/ios-link/$rust_target"
xcodegen generate --spec apps/ios/project.yml
xcodebuild -quiet -project apps/ios/Trames.xcodeproj -scheme Trames -configuration "$configuration" \
  -destination "$destination" -derivedDataPath "apps/ios/build/$platform" \
  CODE_SIGNING_ALLOWED=NO \
  TRAMES_RUST_LIB_DIR="$TRAMES_RUST_LIB_DIR" -skipPackagePluginValidation build

app_bundle="apps/ios/build/$platform/Build/Products/$configuration-$sdk/Trames.app"
python3 scripts/finalize-ios-app.py "$app_bundle"
app_binary="$app_bundle/Trames"
if otool -L "$app_binary" | grep -F 'libtrames_ffi.dylib'; then
  echo 'The app must link the Rust static archive.' >&2
  exit 1
fi
