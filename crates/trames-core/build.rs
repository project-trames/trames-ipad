// SPDX-License-Identifier: GPL-3.0-or-later
fn main() {
    println!("cargo:rustc-cfg=trames_interpreter_conformance");
    println!("cargo:rustc-check-cfg=cfg(trames_interpreter_conformance)");
    // The conformance target compiles the shared Session sources as ARM64.
    // Recognize the other ABI and diagnostic configuration without exposing
    // iPad Cargo features that --all-features could enable.
    println!("cargo:rustc-check-cfg=cfg(feature, values(\"guest-amd64\", \"handoff-probe\"))");
}
