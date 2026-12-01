#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Original gVisor cases through the Linux product's KVM/store entry.

Every chunk gets a fresh store. Abnormal chunks are split; only original XML
plus a matching exit status can establish a passing case.
"""
import argparse
import collections
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT/'runtime/tests/gvisor'))
from run import digest, execute, guest_binary, guest_terminal, guest_wrapper, save, suite_flags, SINGLE_CASE_SUITES, UPSTREAM_WAIT_TIMEOUTS
from chunks import Progress, xml_rows


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ('runner', 'rootfs', 'binaries', 'reference', 'output'):
        p.add_argument('--'+name, type=Path, required=True)
    p.add_argument('--transport', choices=['smccc', 'mmio'], default='smccc')
    p.add_argument('--jobs', type=int, default=2)
    p.add_argument('--cpus', type=int, default=4)
    p.add_argument('--memory-mib', default='auto', help='guest resident memory policy; auto matches Linux named environments')
    p.add_argument('--chunk-size', type=int, default=50)
    p.add_argument('--timeout', type=float, default=30)
    p.add_argument('--suite', action='append')
    p.add_argument('--case', action='append', help='exact suite::GoogleTest case identity for focused retries')
    a = p.parse_args()
    if sys.platform != 'linux' or a.jobs < 1 or not 1 <= a.cpus <= 32 or a.chunk_size < 1 or a.timeout <= 0:
        p.error('requires Linux, positive worker/chunk/timeout values and 1..32 CPUs')
    if os.geteuid() != 0:
        p.error('run as root to preserve the archive UID/GID, ACLs and xattrs in each imported fixture')
    out = a.output.resolve(); out.mkdir(parents=True, exist_ok=False)
    binary = out/'runner'; shutil.copyfile(a.runner, binary); binary.chmod(0o555)
    plan = json.loads((a.reference/'plan.json').read_text())
    known = {s['name']+'::'+c for s in plan['suites'] for c in s['cases']}
    if a.case and set(a.case) - known:
        p.error('unknown case identities: '+', '.join(sorted(set(a.case) - known)))
    if a.suite and set(a.suite) - {s['name'] for s in plan['suites']}:
        p.error('unknown suite selection')
    suites = []
    for s in plan['suites']:
        if a.suite and s['name'] not in a.suite:
            continue
        cases = [c for c in s['cases'] if not a.case or s['name']+'::'+c in a.case]
        if cases:
            suites.append(dict(s, cases=cases))
    if not suites: p.error('no suites selected')
    for s in suites:
        if digest(a.binaries/(s['name']+'_test')) != s['sha256']:
            raise ValueError('original ELF hash differs: '+s['name'])
    save(out/'plan.json', dict(plan, suites=suites, executor='kvm', runtime_sha256=digest(binary),
        rootfs_sha256=digest(a.rootfs), cpus=a.cpus, memory_mib=a.memory_mib, transport=a.transport, fresh_store=True,
        fixture=dict(euid=os.geteuid(), extraction=['tar','--same-owner','--xattrs','--acls'],
                     shared_memory='tmpfs,size=67108864,mode=1777', tmpdir=tempfile.gettempdir()),
        adapter_sha256=digest(Path(__file__)), timeout=a.timeout))
    env = dict(os.environ, TRAMES_KVM_TRANSPORT=a.transport)
    doctor = subprocess.run([str(binary), 'doctor', '--require-kvm', '--json'], env=env, capture_output=True, timeout=15)
    (out/'doctor.json').write_bytes(doctor.stdout)
    if doctor.returncode: raise RuntimeError(doctor.stderr.decode())
    timings = {}
    for f in a.reference.glob('worker-*/results.json'):
        for row in json.loads(f.read_text()): timings[row['suite'], row['case']] = row.get('seconds', 0)

    def worker(index):
        folder = out/('worker-%02d'%index); (folder/'logs').mkdir(parents=True)
        rows = []; serial = 0
        def checkpoint():
            save(folder/'results.json', rows)
        def attempt(suite, selected):
            nonlocal serial
            stem = 'chunk-%06d'%serial; serial += 1
            xml = folder/'logs'/(stem+'.xml')
            stdout = xml.with_suffix('.stdout'); stderr = xml.with_suffix('.stderr')
            if shutil.disk_usage(out).free < 20*1024**3:
                rows.extend(dict(suite=suite,case=c,status='disk_limit',log_stem=stem) for c in selected);checkpoint();return
            def timeout(case):
                return max(a.timeout, UPSTREAM_WAIT_TIMEOUTS.get(suite,{}).get(case,0), min(120,timings.get((suite,case),0)*3+2))
            with tempfile.TemporaryDirectory(prefix='trames-kvm-gvisor-') as tmp:
                tmp = Path(tmp); root = tmp/'root'; root.mkdir()
                subprocess.run(['tar','--same-owner','--xattrs','--acls','-xzf',str(a.rootfs.resolve()),'-C',str(root)], check=True, stdout=subprocess.DEVNULL)
                dest = root/'opt/gvisor'; dest.mkdir(parents=True,exist_ok=True)
                shutil.copyfile(a.binaries/(suite+'_test'),dest/(suite+'_test'));(dest/(suite+'_test')).chmod(0o755)
                shutil.copytree(a.binaries/'runfiles',dest/'runfiles',dirs_exist_ok=True)
                work = '/tmp/gvisor'; guest_xml = work+'/result.xml'
                terminal, wrapper = guest_terminal(suite,guest_wrapper(suite,pid2=True,mount_fusectl=True))
                if suite != 'posix_acl':
                    # Raw `run` bypasses the named environment's boot setup.
                    # Mirror distro::boot::prepare_shared_memory; /dev/shm is
                    # a Linux userspace mount, rather than a kernel policy.
                    wrapper = 'mkdir -p /dev/shm; mount -t tmpfs -o size=67108864,mode=1777 tmpfs /dev/shm; ' + wrapper
                argv = [str(binary),'run','--rootfs',str(root),'--store',str(tmp/'store'),
                        '--memory-mib',a.memory_mib,'--cpus',str(a.cpus),'--network','full',
                        '--timeout-ms',str(int((30+sum(timeout(c) for c in selected))*1000))]
                if terminal == '--pty': argv.append('--pty')
                argv += ['--','/bin/sh','-ec',wrapper,'trames-gvisor',work,*guest_binary(suite),*suite_flags(suite),
                         '--gtest_color=no','--gtest_filter='+':'.join(selected),'--gtest_output=xml:'+guest_xml]
                progress = Progress(stdout,selected,timeout)
                code,timed,seconds = execute(argv,stdout,stderr,30+sum(timeout(c) for c in selected),progress=progress,min_free=20*1024**3)
                exported = subprocess.run([str(binary),'read-file','--store',str(tmp/'store'),'--',guest_xml],capture_output=True,timeout=30)
                if exported.returncode == 0: xml.write_bytes(exported.stdout)
            parsed = xml_rows(xml,code,selected,stderr) if not timed else None
            if parsed is not None:
                rows.extend(dict(r,suite=suite,code=code,seconds=seconds,log_stem=stem) for r in parsed)
            elif len(selected)>1:
                middle = len(selected)//2;attempt(suite,selected[:middle]);attempt(suite,selected[middle:]);return
            else:
                rows.append(dict(suite=suite,case=selected[0],status=str(timed) if timed else 'no_valid_xml',code=code,seconds=seconds,log_stem=stem))
            checkpoint();print(index,len(rows),suite,collections.Counter(r['status'] for r in rows),flush=True)
        for suite in suites[index::a.jobs]:
            size = 1 if suite['name'] in SINGLE_CASE_SUITES else a.chunk_size
            for i in range(0,len(suite['cases']),size):attempt(suite['name'],suite['cases'][i:i+size])
        return [dict(r,logs=folder.name+'/logs/'+r['log_stem']) for r in rows]
    with ThreadPoolExecutor(max_workers=a.jobs) as pool:
        groups = list(pool.map(worker,range(a.jobs)))
    rows = [row for group in groups for row in group];save(out/'results.json',rows)
    counts = dict(collections.Counter(r['status'] for r in rows));save(out/'summary.json',dict(cases=len(rows),counts=counts));print(counts)
    return int(any(r['status'] not in ('passed','skipped') for r in rows))


if __name__ == '__main__':
    raise SystemExit(main())
