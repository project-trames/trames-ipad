#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Plan cross-repository release QA; execute only with --execute (Python 3.9+)."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import signal
import subprocess
import sys
import time
import uuid

ROOT = Path(__file__).resolve().parents[1]
HOSTS = ('macos', 'linux', 'windows')
ENGINES = ('none', 'interpreter', 'jit', 'hvf', 'kvm')
ENGINE_HOSTS = {'none': HOSTS, 'interpreter': HOSTS, 'jit': ('linux', 'windows'),
                'hvf': ('macos',), 'kvm': ('linux',)}


class AcceptanceError(ValueError):
    pass


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def identity(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(value, indent=2, ensure_ascii=False) + '\n')
    temporary.replace(path)


def csv(value):
    return [v.strip() for v in value.split(',') if v.strip()]


def host_name():
    return {'Darwin': 'macos', 'Linux': 'linux', 'Windows': 'windows'}[platform.system()]


def load_manifest(path):
    manifest = json.loads(path.read_text())
    if manifest.get('schema_version') != 1 or not manifest.get('repositories') or not manifest.get('tasks'):
        raise ValueError('manifest requires schema_version=1, repositories and nonempty tasks')
    for name, repo in manifest['repositories'].items():
        if not re.fullmatch(r'[a-z0-9-]+', name) or not isinstance(repo.get('path'), str):
            raise ValueError('invalid repository: ' + name)
        if repo.get('kind', 'git') not in ('git', 'artifacts'):
            raise ValueError('invalid repository kind: ' + name)
    seen = set()
    for task in manifest['tasks']:
        name = task.get('id', '')
        if not re.fullmatch(r'[a-z0-9.-]+', name) or name in seen:
            raise ValueError('invalid or duplicate task id: ' + name)
        seen.add(name)
        if task.get('repository') not in manifest['repositories'] or task.get('tier') not in range(4):
            raise ValueError('invalid repository/tier: ' + name)
        for field, allowed in (('hosts', HOSTS), ('engines', ENGINES)):
            values = task.get(field)
            if not isinstance(values, list) or not values or len(set(values)) != len(values) or set(values) - set(allowed):
                raise ValueError('invalid ' + field + ': ' + name)
        for engine, hosts in task.get('engine_hosts', {}).items():
            if engine not in task['engines'] or not hosts or set(hosts) - set(task['hosts']):
                raise ValueError('invalid engine_hosts override: ' + name)
        runners = [key for key in ('argv', 'workflow', 'blocked') if key in task]
        if len(runners) != 1:
            raise ValueError('task requires exactly one of argv/workflow/blocked: ' + name)
        if 'argv' in task and (not isinstance(task['argv'], list) or not task['argv'] or not all(isinstance(x, str) for x in task['argv'])):
            raise ValueError('argv must be a nonempty string array: ' + name)
        if 'workflow' in task and not all(isinstance(task['workflow'].get(k), str) for k in ('path', 'job')):
            raise ValueError('workflow requires path and job: ' + name)
        if 'blocked' in task and not task['blocked']:
            raise ValueError('blocked requires a concrete reason: ' + name)
        if task.get('timeout', 1800) <= 0:
            raise ValueError('timeout must be positive: ' + name)
        for item in task.get('evidence', []):
            if not isinstance(item.get('path'), str) or not item.get('checks'):
                raise ValueError('JSON evidence requires path and nonempty checks: ' + name)
            if any(not isinstance(c.get('pointer'), list) or 'equals' not in c for c in item['checks']):
                raise ValueError('evidence checks require pointer array and equals: ' + name)
    return manifest


def git(root, *args):
    return subprocess.check_output(['git', '-C', str(root), *args], stderr=subprocess.PIPE)


def source_state(root, excluded=(), active=()):
    """Hash actual tracked/untracked inputs and recursively inspect gitlinks."""
    root = root.resolve()
    if root in active:
        raise ValueError('recursive repository path: ' + str(root))
    head = git(root, 'rev-parse', 'HEAD').decode().strip()
    paths = git(root, 'ls-files', '-z', '--cached', '--others', '--exclude-standard').split(b'\0')
    files = {}
    children = {}
    for raw in sorted(set(paths) - {b''}):
        name = os.fsdecode(raw)
        path = root / name
        if any(path == p or p in path.parents for p in excluded):
            continue
        if path.is_symlink():
            files[name] = {'symlink': os.readlink(path)}
        elif path.is_file():
            files[name] = {'sha256': digest(path), 'executable': bool(path.stat().st_mode & 0o111)}
        elif path.is_dir() and (path / '.git').exists():
            children[name] = source_state(path, excluded, active + (root,))
        else:
            files[name] = {'missing': True}
    pins = {}
    for entry in git(root, 'ls-files', '--stage', '-z').split(b'\0'):
        metadata, _, name = entry.partition(b'\t')
        if metadata.startswith(b'160000 '):
            _, sha, stage = metadata.split()
            pins.setdefault(os.fsdecode(name), {})[stage.decode()] = sha.decode()
    return {'head': head, 'files_sha256': identity(files), 'gitlinks': pins, 'submodules': children}


def repositories(manifest, root, overrides):
    result = {}
    for name, repo in manifest['repositories'].items():
        result[name] = (root / overrides.get(name, repo['path'])).resolve()
    return result


def matrix(manifest, repos, hosts, engines, only, tier):
    rows = []
    for task in manifest['tasks']:
        if task['tier'] > tier or (only and task['id'] not in only) or task['repository'] not in repos:
            continue
        for host in task['hosts']:
            for engine in task['engines']:
                supported = task.get('engine_hosts', {}).get(engine, ENGINE_HOSTS[engine])
                if host in hosts and host in supported and (engine == 'none' or engine in engines):
                    rows.append(dict(task=task, host=host, engine=engine,
                                     id=task['id'] + '.' + host + '.' + engine))
    return rows


def render(value, variables):
    # Literal replacement preserves JSON braces and shell metacharacters in argv.
    for key, replacement in variables.items():
        value = value.replace('{' + key + '}', str(replacement))
    if re.search(r'\{(?:input|repo):[^}]+\}', value):
        raise ValueError('unresolved path binding: ' + value)
    return value


def tree_hash(path):
    if path.is_symlink():
        raise ValueError('input must not be a symlink: ' + str(path))
    if path.is_file():
        return digest(path)
    if not path.is_dir():
        raise ValueError('missing input: ' + str(path))
    return identity({str(p.relative_to(path)): {'link': os.readlink(p)} if p.is_symlink()
                     else digest(p) for p in sorted(path.rglob('*')) if p.is_file() or p.is_symlink()})


def check_evidence(task, variables):
    files = {}
    for item in task.get('evidence', []):
        path = Path(render(item['path'], variables)).resolve()
        try:
            value = json.loads(path.read_text())
            for check in item['checks']:
                actual = value
                for key in check['pointer']:
                    actual = actual[key]
                expected = check['equals']
                if type(actual) is not type(expected) or actual != expected:
                    raise ValueError('assertion mismatch: ' + str(check['pointer']))
        except (OSError, ValueError, KeyError, IndexError, TypeError) as error:
            raise AcceptanceError('invalid acceptance evidence: ' + str(path) + ': ' + str(error)) from error
        files[str(path)] = digest(path)
    return files


def verified(prior, fingerprint):
    if prior.get('status') != 'passed' or prior.get('fingerprint') != fingerprint or not prior.get('files'):
        return False
    try:
        return all(digest(Path(p)) == sha for p, sha in prior['files'].items())
    except OSError:
        return False


def execute(argv, cwd, env, folder, timeout):
    began = time.monotonic()
    process = None
    with (folder / 'stdout.log').open('wb') as stdout, (folder / 'stderr.log').open('wb') as stderr:
        try:
            process = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                                       stdout=stdout, stderr=stderr, start_new_session=True)
            process.wait(timeout=timeout)
            status = 'passed' if process.returncode == 0 else 'failed'
        except subprocess.TimeoutExpired:
            status = 'timed_out'
        finally:
            if process is not None:
                if os.name == 'posix':
                    try:
                        os.killpg(process.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                elif process.poll() is None:
                    subprocess.run(['taskkill', '/PID', str(process.pid), '/T', '/F'],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                process.wait()
    return dict(status=status, exit_code=process.returncode, seconds=time.monotonic() - began)


def receipt(output, report):
    report['counts'] = dict(Counter(row['status'] for row in report['results']))
    report['passed'] = report['mode'] == 'execute' and bool(report['results']) and all(
        row['status'] == 'passed' for row in report['results'])
    save(output / 'summary.json', report)
    save(output / 'runs' / report['run_id'] / 'summary.json', report)
    lines = ['# Trames release QA', '', 'Mode: ' + report['mode'],
             'Selected scope passed: ' + str(report['passed']),
             'This receipt covers only the selected repositories/hosts/engines/tasks.', '',
             '| Task | Status | Detail |', '| --- | --- | --- |']
    for row in report['results']:
        detail = row.get('reason', '')
        if row.get('output'):
            detail += ' [logs](<' + str(Path(row['output'])) + '>)'
        lines.append('| ' + row['id'] + ' | ' + row['status'] + ' | ' + detail.replace('|', '\\|').replace('\n', ' ') + ' |')
    (output / 'summary.md').write_text('\n'.join(lines) + '\n')


def main(argv=None):
    arguments = list(sys.argv[1:] if argv is None else argv)
    if '--acceptance' in arguments:
        import runpy
        entry = runpy.run_path(str(ROOT / 'scripts/release_acceptance.py'))
        arguments.remove('--acceptance')
        return entry['main'](arguments, globals())
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=ROOT)
    parser.add_argument('--manifest', type=Path, default=ROOT / 'tests/release-gate/manifest.json')
    parser.add_argument('--tier', type=int, choices=range(4), default=3, help='include tiers 0 through N')
    parser.add_argument('--repositories', default='all')
    parser.add_argument('--repo', action='append', default=[], metavar='NAME=PATH')
    parser.add_argument('--input', action='append', default=[], metavar='NAME=PATH')
    parser.add_argument('--hosts', default='current', help='current, all, or macos,linux,windows')
    parser.add_argument('--engines', default='interpreter,jit,hvf,kvm')
    parser.add_argument('--only', default='', help='comma-separated exact task IDs; scoped result only')
    parser.add_argument('--output', type=Path, default=ROOT / 'target/release-gate')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--execute', action='store_true', help='actually run the selected commands')
    mode.add_argument('--dry-run', action='store_true', help='plan only (the default)')
    parser.add_argument('--resume', action='store_true', help='verify and reuse matching passed evidence')
    parser.add_argument('--list', action='store_true', help='print matrix without writing reports')
    args = parser.parse_args(argv)
    try:
        manifest = load_manifest(args.manifest)
        overrides = dict(x.split('=', 1) for x in args.repo)
        inputs = {k: Path(v).resolve() for k, v in (x.split('=', 1) for x in args.input)}
        selected = set(manifest['repositories']) if args.repositories == 'all' else set(csv(args.repositories))
        hosts = set(HOSTS) if args.hosts == 'all' else {host_name()} if args.hosts == 'current' else set(csv(args.hosts))
        engines, only = set(csv(args.engines)), set(csv(args.only))
        if (selected | set(overrides)) - set(manifest['repositories']):
            raise ValueError('unknown repository selector/override')
        if not hosts or hosts - set(HOSTS) or engines - set(ENGINES):
            raise ValueError('unknown/empty host or engine selector')
        if only - {t['id'] for t in manifest['tasks']}:
            raise ValueError('unknown task selector')
        repos = repositories(manifest, args.root.resolve(), overrides)
        rows = matrix(manifest, selected, hosts, engines, only, args.tier)
        if not rows:
            raise ValueError('selection produced no tasks')
        output = args.output.resolve()
        # Reports/cache must never overwrite source files.
        for path in repos.values():
            if output == path or output in path.parents:
                raise ValueError('output must not contain a repository')
        if args.list:
            for row in rows:
                print(row['id'], 'BLOCKED: ' + row['task']['blocked'] if 'blocked' in row['task'] else 'COMMAND')
            return 0
        if args.execute and hosts != {host_name()}:
            raise ValueError('execute only supports the current host; use separate host runs')
        previous = json.loads((output / 'summary.json').read_text()) if args.resume and (output / 'summary.json').is_file() else {}
        prior = {r['id']: r for r in previous.get('results', [])}
        context = dict(system=platform.system(), arch=platform.machine(), kernel=platform.release(),
                       python=sys.version, executable=sys.executable,
                       environment_sha256=identity(dict(os.environ)))
        if args.execute and any('workflow' in r['task'] or 'cargo' in r['task'].get('argv', []) for r in rows):
            for tool, flags in (('rustc', ['-vV']), ('cargo', ['--version'])):
                if shutil.which(tool):
                    context[tool] = subprocess.check_output([tool] + flags, stderr=subprocess.STDOUT, timeout=20).decode()
        stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '-' + uuid.uuid4().hex[:8]
        report = dict(schema_version=1, mode='execute' if args.execute else 'plan',
                      run_id=stamp, context=context, tier=args.tier, repositories={},
                      selection=dict(repositories=sorted(selected), hosts=sorted(hosts), engines=sorted(engines), only=sorted(only)),
                      results=[dict(id=r['id'], repository=r['task']['repository'], host=r['host'],
                                    engine=r['engine'], status='not_run') for r in rows])
        used = {r['task']['repository'] for r in rows}
        states = {}
        for name in sorted(used):
            path = repos[name]
            entry = dict(path=str(path), kind=manifest['repositories'][name].get('kind', 'git'))
            try:
                if entry['kind'] == 'git':
                    entry['source'] = source_state(path, (output,))
                    states[name] = entry['source']
                elif not path.is_dir():
                    raise ValueError('missing artifact directory')
            except (OSError, ValueError, subprocess.CalledProcessError) as error:
                entry['error'] = str(error)
            report['repositories'][name] = entry
        receipt(output, report)
        for row, result in zip(rows, report['results']):
            task, repo = row['task'], repos[row['task']['repository']]
            folder = output / 'runs' / stamp / row['id']
            variables = dict(root=args.root.resolve(), repository=repo, engine=row['engine'],
                             host=row['host'], python=sys.executable, output=folder)
            variables.update({'repo:' + k: v for k, v in repos.items()})
            variables.update({'input:' + k: v for k, v in inputs.items()})
            reason = task.get('blocked') or report['repositories'][task['repository']].get('error')
            arch = 'arm64' if platform.machine().lower() in ('arm64', 'aarch64') else platform.machine().lower()
            if task.get('architectures') and arch not in task['architectures']:
                reason = 'requires architecture: ' + ','.join(task['architectures'])
            if reason:
                result.update(status='blocked', reason=reason)
            elif not args.execute:
                result.update(status='planned', command=task.get('argv', task.get('workflow')))
            else:
                folder.mkdir(parents=True, exist_ok=True)
                result['output'] = str(folder)
                try:
                    input_names = task.get('inputs', [])
                    missing = set(input_names) - set(inputs)
                    if missing:
                        raise ValueError('missing --input: ' + ','.join(sorted(missing)))
                    input_hashes = {k: tree_hash(inputs[k]) for k in input_names}
                    base_key = identity(dict(task=task, host=row['host'], engine=row['engine'],
                                             sources=states, inputs=input_hashes, context=context,
                                             bindings={k: str(v) for k, v in repos.items()},
                                             runner=digest(Path(__file__)), manifest=digest(args.manifest)))
                    variables['cache'] = output / 'workflow-cache' / row['id'] / base_key
                    environment = dict(os.environ)
                    environment.update({k: render(v, variables) for k, v in task.get('env', {}).items()})
                    if 'workflow' in task:
                        workflow = task['workflow']
                        command = [sys.executable, str(args.root.resolve() / 'scripts/run-local-ci.py'),
                                   '--root', str(repo), '--workflow', workflow['path'], '--job', workflow['job'],
                                   '--output', str(variables['cache'])]
                        if args.resume:
                            command.append('--resume')
                        if workflow.get('native_arm64'):
                            command.append('--native-arm64')
                    else:
                        command = [render(v, variables) for v in task['argv']]
                    result['fingerprint'] = base_key
                    result['command'] = command
                    old = prior.get(row['id'], {})
                    # Workflow jobs delegate step reuse to run-local-ci, never an outer PASS cache.
                    if 'workflow' not in task and args.resume and verified(old, base_key):
                        result.update(old, reused=True)
                    else:
                        result.update(execute(command, repo, environment, folder, task.get('timeout', 1800)))
                        result['files'] = {str(folder / name): digest(folder / name) for name in ('stdout.log', 'stderr.log')}
                        if result['status'] == 'passed':
                            result['files'].update(check_evidence(task, variables))
                        if 'workflow' in task and result['status'] == 'passed':
                            summary = variables['cache'] / 'summary.json'
                            nested = json.loads(summary.read_text())
                            if not nested.get('completed') or not nested.get('steps') or any(s.get('status') != 'passed' for s in nested['steps']):
                                raise AcceptanceError('workflow receipt is incomplete')
                            result['files'][str(summary)] = digest(summary)
                    if (any(source_state(repos[k], (output,)) != v for k, v in states.items())
                            or any(tree_hash(inputs[k]) != v for k, v in input_hashes.items())):
                        result.update(status='invalidated', reason='source or fixture changed during run; freeze inputs and retry')
                except KeyboardInterrupt:
                    result.update(status='interrupted', reason='interrupted by user')
                    receipt(output, report)
                    return 130
                except AcceptanceError as error:
                    result.update(status='failed', reason=str(error))
                except ValueError as error:
                    result.update(status='blocked', reason=str(error))
                except (OSError, KeyError, TypeError, IndexError, subprocess.SubprocessError) as error:
                    result.update(status='infrastructure_error', reason=str(error))
                save(folder / 'result.json', result)
            print(result['status'].upper(), row['id'], result.get('reason', ''), flush=True)
            receipt(output, report)
            if result['status'] == 'invalidated':
                break
        return 0 if not args.execute or report['passed'] else 1
    except (ValueError, OSError, KeyError, TypeError, subprocess.SubprocessError) as error:
        parser.error(str(error))


if __name__ == '__main__':
    sys.exit(main())
