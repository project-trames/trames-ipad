#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Compare default V8 and V8 --jitless on the same cooperative CPU interpreter.

Requires a disposable prepared code-server store (docs/guides/code-server.md),
Playwright and Chromium. This is a manual performance probe, not a CI unit test.
The browser remains native; NODE_OPTIONS also disables JIT in guest child Nodes.
Each sample starts a new server process with an independent, fresh user profile.
Host page caches are not flushed. Run without concurrent builds or other probes.
"""
import argparse
import hashlib
import http.client
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import signal
import socket
import statistics
import subprocess
import threading
import time
import uuid


def save(path, value):
    path.write_text(json.dumps(value, indent=2) + '\n')


def stop(process):
    if process.poll() is None:
        os.killpg(process.pid, signal.SIGTERM)
        try:
            process.wait(timeout=20)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()


def browser_probe(url, folder, timeout, handshake_ms, browser_cpus):
    from playwright.sync_api import sync_playwright
    previous = os.sched_getaffinity(0) if browser_cpus else None
    if browser_cpus:
        os.sched_setaffinity(0, browser_cpus)
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True, args=['--no-sandbox'], handle_sigint=False)
            try:
                page = browser.new_page(viewport={'width': 1280, 'height': 900})
                browser_platform = page.evaluate('navigator.platform')
                modifier = 'Meta' if 'Mac' in browser_platform else 'Control'
                page.set_default_timeout(timeout * 1000)
                page.add_init_script(f'globalThis.TRAMES_REMOTE_HANDSHAKE_TIMEOUT_MS={handshake_ms};')
                console = []
                page.on('console', lambda msg: console.append({'type': msg.type, 'text': msg.text}))
                visible = "Array.from(document.querySelectorAll('.part.editor .monaco-editor .view-lines')).some(e => e.innerText.replace(/\\u00a0/g, ' ').includes('hello Trames code-server'))"
                began = time.monotonic()
                page.goto(url + '/?folder=/root/project', wait_until='domcontentloaded', timeout=timeout * 1000)
                page.locator('.part.sidebar').get_by_text('hello.txt', exact=True).first.dblclick()
                page.wait_for_function(visible, timeout=timeout * 1000)
                result = {'file_ready_seconds': time.monotonic() - began,
                          'browser_platform': browser_platform, 'reopen_seconds': []}
                for _ in range(3):
                    page.keyboard.press(modifier + '+w')
                    # Require the old editor to close before timing the next open.
                    page.wait_for_function('!(' + visible + ')', timeout=timeout * 1000)
                    began = time.monotonic()
                    page.keyboard.press(modifier + '+p')
                    page.locator('.quick-input-widget input').fill('/root/project/hello.txt')
                    page.locator('.quick-input-list .monaco-list-row').filter(has_text='hello.txt').first.wait_for(state='visible')
                    page.keyboard.press('Enter')
                    page.wait_for_function(visible, timeout=timeout * 1000)
                    result['reopen_seconds'].append(time.monotonic() - began)
                ack = threading.Event()
                token = uuid.uuid4().hex

                class Handler(BaseHTTPRequestHandler):
                    def do_GET(self):
                        if self.path == '/' + token:
                            ack.set()
                        self.send_response(200)
                        self.end_headers()
                        self.wfile.write(b'ok')

                    def log_message(self, *args):
                        pass

                receiver = HTTPServer(('127.0.0.1', 0), Handler)
                worker = threading.Thread(target=receiver.serve_forever, daemon=True)
                worker.start()
                try:
                    began = time.monotonic()
                    page.keyboard.press('Escape')
                    page.keyboard.press('Control+`')
                    terminal = page.locator('.xterm-helper-textarea').first
                    terminal.wait_for(state='attached')
                    terminal.focus()
                    page.keyboard.insert_text(f'/bin/busybox wget -q -O /dev/null http://127.0.0.1:{receiver.server_port}/{token}')
                    page.keyboard.press('Enter')
                    deadline = time.monotonic() + timeout
                    while not ack.is_set() and time.monotonic() < deadline:
                        page.wait_for_timeout(20)
                    result['terminal_first_command_seconds'] = time.monotonic() - began
                    result['terminal_ack'] = ack.is_set()
                    if not ack.is_set():
                        raise TimeoutError('No receipt from the command executed in the guest terminal')
                finally:
                    receiver.shutdown()
                    receiver.server_close()
                    worker.join()
                save(folder / 'console.json', console)
                page.screenshot(path=str(folder / 'workbench.png'))
                return result
            finally:
                browser.close()
    finally:
        if previous is not None:
            os.sched_setaffinity(0, previous)


def sample(args, lane, folder):
    folder.mkdir()
    node_options = '--jitless' if lane == 'jitless' else ''
    base = ([ 'taskset', '-c', args.affinity ] if args.affinity else []) + [
        str(args.runner.resolve()), '--storage', str(args.store.resolve()), '--cpus', str(args.cpus),
        '--memory-budget', '3GiB', '--process-memory-budget', '1GiB',
        '--max-instructions', str(2**64 - 1), '--musl-libc', str(args.musl.resolve()),
        '--accelerator', 'pure', '--env', 'LD_LIBRARY_PATH=' + args.library_path,
        '--env', 'SHELL=/bin/sh', '--env', 'NODE_OPTIONS=' + node_options,
        '--env', f'CODE_SERVER_HANDSHAKE_TIMEOUT_MS={args.handshake_ms}', '--guest']
    entry = [args.node, args.entry]
    result = {'lane': lane, 'node_options': node_options, 'base': base, 'passed': False}
    record = folder / 'result.json'
    save(record, result)
    try:
        began = time.monotonic()
        with (folder / 'version.log').open('wb') as log:
            process = subprocess.Popen(base + entry + ['--version'], stdout=log, stderr=log, start_new_session=True)
            try:
                code = process.wait(timeout=args.timeout)
            finally:
                stop(process)
        result.update(version_seconds=time.monotonic() - began, version_exit=code)
        text = (folder / 'version.log').read_text()
        assert code == 0 and args.expected_version in text, text
        with socket.socket() as listener:
            listener.bind(('127.0.0.1', 0))
            port = listener.getsockname()[1]
        profile = '/root/jitless-perf-' + uuid.uuid4().hex
        result['profile'] = profile
        command = base + entry + ['--auth', 'none', '--bind-addr', f'127.0.0.1:{port}',
            '--user-data-dir', profile, '--extensions-dir', profile + '-extensions',
            '--disable-telemetry', '--disable-update-check', '--disable-workspace-trust', '/root/project']
        result['command'] = command
        save(record, result)
        with (folder / 'server.log').open('wb') as log:
            began = time.monotonic()
            process = subprocess.Popen(command, stdout=log, stderr=log, start_new_session=True)
            try:
                deadline = began + args.timeout
                while time.monotonic() < deadline:
                    assert process.poll() is None, 'Server exited before HTTP readiness'
                    connection = http.client.HTTPConnection('127.0.0.1', port, timeout=1)
                    try:
                        connection.request('GET', '/healthz')
                        response = connection.getresponse()
                        response.read()
                        if response.status == 200:
                            result['http_seconds'] = time.monotonic() - began
                            break
                    except OSError:
                        pass
                    finally:
                        connection.close()
                    time.sleep(.03)
                else:
                    raise TimeoutError('HTTP readiness deadline')
                save(record, result)
                result.update(browser_probe(f'http://127.0.0.1:{port}', folder, args.timeout,
                                            args.handshake_ms, args.browser_cpus))
                assert process.poll() is None, 'Server exited during browser probe'
                result['passed'] = True
            finally:
                stop(process)
    except Exception as error:
        result['error'] = str(error)
    finally:
        save(record, result)
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ['runner', 'store', 'musl', 'output']:
        p.add_argument('--' + name, required=True, type=Path)
    p.add_argument('--node', default='/opt/code-server/runtime/bin/node')
    p.add_argument('--entry', default='/opt/code-server/out/node/entry.js')
    p.add_argument('--library-path', default='/opt/code-server/runtime/lib')
    p.add_argument('--expected-version', required=True)
    p.add_argument('--cpus', type=int, default=4)
    p.add_argument('--affinity', default='', help='Linux host CPUs for interpreter workers, e.g. 0-3')
    p.add_argument('--browser-cpus', default='', help='Separate Linux host CPUs for Chromium, e.g. 4,5')
    p.add_argument('--rounds', type=int, default=3)
    p.add_argument('--timeout', type=int, default=300)
    p.add_argument('--handshake-ms', type=int, default=10000,
                   help='Both server and browser; set 300000 explicitly for slow interpreter performance probes')
    args = p.parse_args()
    if args.rounds < 1 or args.timeout < 1 or not 10000 <= args.handshake_ms <= 600000:
        p.error('Invalid rounds, timeout or handshake allowance')
    args.browser_cpus = {int(cpu) for cpu in args.browser_cpus.split(',') if cpu}
    args.output.mkdir(parents=True, exist_ok=False)
    report = {'executor': 'cooperative CPU interpreter; software JIT disabled',
              'v8_lanes': ['default', 'jitless'], 'handshake_ms': args.handshake_ms,
              'cache_policy': 'fresh user profiles, warm host page caches',
              'host': list(os.uname()), 'guest_cpus': args.cpus,
              'worker_affinity': args.affinity, 'browser_cpus': sorted(args.browser_cpus),
              'musl_sha256': hashlib.sha256(args.musl.read_bytes()).hexdigest(),
              'runner_sha256': hashlib.sha256(args.runner.read_bytes()).hexdigest(), 'samples': []}
    # Alternate order so one lane is not always favoured by host warmup.
    for round_number in range(args.rounds):
        for lane in (['default', 'jitless'] if round_number % 2 == 0 else ['jitless', 'default']):
            result = sample(args, lane, args.output / f'{round_number + 1}-{lane}')
            report['samples'].append(result)
            save(args.output / 'report.json', report)
            print(json.dumps(result), flush=True)
    report['passed'] = all(s['passed'] for s in report['samples'])
    report['medians'] = {}
    for lane in ['default', 'jitless']:
        samples = [s for s in report['samples'] if s['lane'] == lane and s['passed']]
        if len(samples) == args.rounds:
            report['medians'][lane] = {key: statistics.median(s[key] for s in samples)
                for key in ['version_seconds', 'http_seconds', 'file_ready_seconds', 'terminal_first_command_seconds']}
            report['medians'][lane]['reopen_seconds'] = statistics.median(
                seconds for s in samples for seconds in s['reopen_seconds'])
    if len(report['medians']) == 2:
        report['jitless_over_default'] = {key: value / report['medians']['default'][key]
                                        for key, value in report['medians']['jitless'].items()}
    save(args.output / 'report.json', report)
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
