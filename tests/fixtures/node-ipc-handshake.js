// SPDX-License-Identifier: GPL-3.0-or-later
// The same pipe/IPC topology and 10-second allowance as code-server's wrapper.
'use strict';
const fs = require('fs');
const cp = require('child_process');
const file = `/tmp/trames-qa-ipc-${process.pid}.js`;
fs.writeFileSync(file, `
  console.error('CHILD_STARTED');
  process.on('message', message => {
    if (message.type !== 'handshake') process.exit(3);
    process.send({type: 'ack'}, () => process.exit(0));
  });
  process.send({type: 'handshake'});
`);
const began = Date.now();
const child = cp.fork(file, {stdio: ['pipe', 'pipe', 'pipe', 'ipc']});
child.stdout.pipe(process.stdout);
child.stderr.pipe(process.stderr);
let acknowledged = false;
const timeout = setTimeout(() => {
  console.error('IPC_TIMEOUT');
  child.kill('SIGKILL');
  process.exitCode = 2;
}, 10000);
child.on('message', message => {
  if (message.type === 'handshake') child.send({type: 'handshake'});
  else if (message.type === 'ack') acknowledged = true;
});
child.on('error', error => { console.error(error); process.exitCode = 4; });
child.on('exit', (code, signal) => {
  clearTimeout(timeout);
  fs.unlinkSync(file);
  if (code !== 0 || signal || !acknowledged) process.exitCode = 1;
  console.log(JSON.stringify({acknowledged, code, signal, milliseconds: Date.now()-began}));
});
