#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Launcher for the prepared ARM64 musl package described in docs/guides/code-server.md.
set -eu
base=/opt/code-server
data=$base/data
export PATH="$base/runtime/bin:$PATH"
export LD_LIBRARY_PATH="$base/runtime/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
export VSCODE_CLI=1 CODE_SERVER_HANDSHAKE_TIMEOUT_MS=300000
export NODE_OPTIONS="${NODE_OPTIONS:+$NODE_OPTIONS }--jitless"
if [ "$#" -eq 0 ]; then
    mkdir -p "$HOME/project"
    set -- "$HOME/project"
fi
exec "$base/runtime/bin/node" "$base/node_modules/code-server/out/node/entry.js" \
    --user-data-dir "$data" --disable-telemetry --disable-update-check \
    --bind-addr 127.0.0.1:8080 "$@"
