#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Run in the existing QA Alpine guest. No network or system npm changes.
set -eu
cd /opt/trames-release-qa/code-server-npm/node_modules/code-server/lib/vscode
root=/opt/trames-release-qa/node24
export PATH="$root/bin:$PATH"
test -f "$root/include/node/node.h"
test "$(node -p 'process.versions.node.split(".")[0]')" = 24
case "${1-}" in
    --rebuild)
        backup=$(mktemp -d /opt/trames-release-qa/qa-node-XXXXXX)
        echo "$backup"
        for module in node-pty @vscode/spdlog @vscode/sqlite3; do
            (
                cd "node_modules/$module"
                test -f binding.gyp
                name=${module##*/}
                if test -e build; then mv build "$backup/$name-build"; fi
                node "$root/lib/node_modules/npm/node_modules/node-gyp/bin/node-gyp.js" \
                    rebuild --nodedir="$root" >"$backup/$name.log" 2>&1 || {
                    tail -22 "$backup/$name.log"
                    if test -e build; then mv build "$backup/$name-failed"; fi
                    if test -e "$backup/$name-build"; then mv "$backup/$name-build" build; fi
                    exit 1
                }
            )
        done ;;
    '') ;;
    *) exit 2 ;;
esac

# Loading the foreign prebuilt binding alone did not catch a spawn-time crash.
node <<'JS'
const pty = require('node-pty')
require('@vscode/spdlog')
const sqlite = require('@vscode/sqlite3')
const db = new sqlite.Database(':memory:')
db.get('SELECT 42 AS answer', (error, row) => {
    if (error || row.answer !== 42) throw error || Error('SQLite result mismatch')
    db.close()
    console.log('SQLite OK')
})
const modules = Object.keys(require.cache)
for (const name of ['node-pty/build/Release/pty.node', '@vscode/spdlog/build/Release/spdlog.node', '@vscode/sqlite3/build/Release/vscode-sqlite3.node']) {
    const expected = process.cwd() + '/node_modules/' + name
    if (!modules.includes(expected)) throw Error('expected local module ' + expected)
    console.log(expected)
}
const child = pty.spawn('/bin/sh', ['-c', 'echo qa-ok'])
let output = ''
process.exitCode = 1
const timer = setTimeout(() => child.kill(), 10000)
child.onData(data => output += data)
child.onExit(({exitCode, signal}) => {
    clearTimeout(timer)
    console.log(JSON.stringify({output, exitCode, signal}))
    if (output.trim() === 'qa-ok' && exitCode === 0 && !signal) process.exitCode = 0
})
JS
