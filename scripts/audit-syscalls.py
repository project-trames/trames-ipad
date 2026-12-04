#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Historical Linux 6.12 audit for the pre-macro syscall dispatchers.

Input numbers are retained from the published 0.4 audit. Matching a dispatch arm
establishes an implementation entry, not conformance of every argument/flag.
Current trees must use runtime/scripts/audit-syscall-entries.py instead.
"""
import argparse
import collections
import csv
import hashlib
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'docs/validation'
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--prefix', default='compatibility-current', help='Output basename; historical reports are kept when explicitly named')
args = parser.parse_args()
if 'syscall_dispatch!' in (ROOT / 'runtime/crates/trames-linux/src/state.rs').read_text():
    parser.error('Legacy dispatcher audit is obsolete. Use python3 runtime/scripts/audit-syscall-entries.py --output /tmp/syscall-entries.json (entry presence only).')
assert re.fullmatch(r'[a-z0-9][a-z0-9.-]*', args.prefix), 'invalid report prefix'
found = {}
for source in ('runtime/crates/trames-session/src/process.rs', 'runtime/crates/trames-linux/src/state.rs'):
    lines = (ROOT / source).read_text().splitlines()
    function = next(i for i, line in enumerate(lines) if line.startswith('    fn syscall('))
    start = next(i for i in range(function, len(lines)) if lines[i] == '        match number {')
    for i in range(start + 1, len(lines)):
        line = lines[i]
        if line == '        }':
            break
        if not re.match(r'^ {12}\d', line):
            continue
        arm = line.strip()
        next_line = i + 1
        while '=>' not in arm:
            arm += ' ' + lines[next_line].strip()
            next_line += 1
        arm = arm.split('=>')[0].split(' if ')[0]
        for branch in arm.split('|'):
            branch = branch.strip()
            if re.fullmatch(r'\d+', branch):
                numbers = [int(branch)]
            elif re.fullmatch(r'\d+\.\.=\d+', branch):
                low, high = map(int, branch.split('..='))
                numbers = range(low, high + 1)
            else:
                continue
            for number in numbers:
                found.setdefault(number, f'{source}:{i + 1}')
rows = list(csv.DictReader((OUT / 'compatibility-0.4-syscalls.csv').open()))
notes = {
    425: 'Bounded guest io_uring: 64-byte SQE/16-byte CQE, SINGLE_MMAP/NODROP/EXT_ARG features, CQSIZE/CLAMP and shared memfd backing; no SQPOLL/IOPOLL, NO_MMAP or extended entry formats. See docs/architecture/io-uring.md.',
    426: '30-opcode compatibility implementation; 17 worker opcodes cover fixed/provided buffers, RECV/POLL/TIMEOUT multishot, links/drain, timeout/poll update and cancellation. GETEVENTS/EXT_ARG and CQ ppoll/epoll use original resource/host events. Queue and group leases exclude byte I/O; in-flight noncancelable requests report EALREADY. Setup, new pins/files/FDs, paths/connections, restricted files and background requests without retained execution contexts still require lifecycle checkpoints. See docs/architecture/io-uring.md.',
    427: 'Probe, retained fixed files/update/unregister, private anonymous fixed buffers/unregister, eventfd and provided descriptor ring registration/status/unregister. Probe, fixed-buffer/eventfd unregister and pbuf status/unregister are worker-local; new pins/file tables keep owner lifecycle boundaries. Shared/file/device pin, pbuf MMAP/INC, personalities/restrictions/registered rings unsupported.',
    47: "Mode-zero fallocate reserves guest file quota and grows regular/memfd files while preserving bytes and file offset. Enforces writable descriptors, signed range validation, seals and storage limits; KEEP_SIZE, hole punching and physical host block reservation are unsupported.",
    49: 'Resolve and validate a guest directory, then replace cwd in the canonical CLONE_FS context; visible immediately to sharers without coordinator propagation. Path operation still joins.',
    50: 'fchdir uses the retained directory/mount capability and updates the canonical CLONE_FS context; independent FS domains remain separate. Path operation still joins.',
    166: 'Nine-bit fs_struct umask, shared by CLONE_FS and copied by fork/unshare. Owner and worker use the same relaxed atomic exchange and return the old value; no global lock, peer propagation or ordinary guest-memory fence.',
    26: 'Guest inode notification instance, NONBLOCK/CLOEXEC, whole-record read, FIONREAD, dup/fork/exec lifetime, poll and level/edge/ONESHOT epoll; bounded/coalesced queue with overflow. Shared instance lifetime and weak shared-inode registration index, plus direct worker read/readv/query/waits; byte snapshots do not retain the instance. Last accepted instance lease may clear registrations on its releasing worker. Readv preserves whole records per iovec. Creation/FD installation and the complete OFD lifetime retain owner metadata; the file-close notification lease is shared and can emit events on its final worker release. No host file notifications.',
    27: 'Inode watches, read/search permissions, ONLYDIR/DONT_FOLLOW/MASK_ADD/MASK_CREATE/ONESHOT/EXCL_UNLINK; VFS create/delete/rename cookies, access/modify/attributes/open/last-close. Eligible worker file reads/in-place writes directly emit ACCESS/MODIFY through weak queue/watch-generation targets; path registration remains owner-side. Close notifications use live shared inode registrations and a coherent parent/name/link snapshot; late watches, rename, EXCL_UNLINK and close-before-delete ordering survive worker release. No automatic recursive watches, IN_UNMOUNT or host Bridge mutations; pathless metadata changes fan out to linked parent directories.',
    28: 'Remove a live watch and queue IN_IGNORED, including shared descriptors; invalid descriptor/watch errors. Worker and owner use the same per-instance watch/event transaction and immediately remove the shared registration index/mark; notify waiters outside queue/index locks. Existing-watch update is atomic with its existence check, so a consumed one-shot WD is never revived. Repeated removal or a consumed one-shot returns EINVAL; stale watch IDs never notify a replacement.',
    52: "FD mode changes include a shared anonymous-pipe inode, ownership/FOWNER/FSETID checks, fork/dup identity; existing pipe endpoint access is retained.",
    55: "FD ownership changes include shared anonymous-pipe inode metadata, CHOWN checks and -1 preservation. Anonymous pipe metadata is volatile and never checkpoints the disk store.",
    74: 'Guest signalfd4 mask/create/update, NONBLOCK/CLOEXEC, read/readv whole 128-byte records, short reads/EFAULT dequeue, dup/fork/exec, proc fdinfo and selected poll/pselect/epoll level/ONESHOT readiness. Private task and shared process pending queues, standard coalescing, bounded RT FIFO for implemented producers, sender PID/UID and child/timer metadata. No rt_sigqueueinfo/rt_tgsigqueueinfo or complete Linux cross-fork epoll wake-queue binding.',
    136: 'Blocked pending bits from both private thread and shared process queues; proc exposes separate SigPnd/ShdPnd.',
    137: 'rt_sigtimedwait consumes private then shared queues with Linux signal priority, sender namespace translation and UID, timeout and interruption.',
    90: 'Guest capget v1/v2/v3, version negotiation including NULL-data query, namespace-local task lookup and per-thread E/P/I sets; bounded output preflight.',
    91: 'Guest capset self/own TID only; effective/permitted/inheritable subset and bounding/SETPCAP rules, ambient reduction, high-bit masking. No cross-task capset or file capability xattrs.',
    95: 'waitid P_ALL/P_PID/P_PGID, EXITED/STOPPED/CONTINUED, NOHANG/NOWAIT and WALL; namespace-local siginfo IDs, fault preflight, nohang zero info. No P_PIDFD/clone-signal variants; rusage is currently zero as with wait4.',
    167: 'Task-local KEEPCAPS, SECUREBITS/locks, CAPBSET_READ/DROP, irreversible NO_NEW_PRIVS and ambient query/raise/lower/clear; enforced capset/UID/exec semantics. GET/SET_DUMPABLE 0/1 shares with CLONE_VM, copies on fork, resets on exec/credential transitions and protects sensitive proc reads/links. PDEATHSIG GET/SET, creator-thread exit and sender metadata, fork reset, ordinary exec preservation and effective/fs UID/GID reset. Retains NAME and thread-group CHILD_SUBREAPER; no core-file writer, full ptrace or seccomp, other options EINVAL.',
    129: 'PID namespace visibility for process/group/broadcast kill; guest credentials, namespace init handler protection, ancestor KILL/STOP, exported signal sender translation. Standard pending signals coalesce; RT signals from kill queue FIFO by number, process-wide pending is shared by threads. Fixed 4096-entry queue budget, not per-UID RLIMIT_SIGPENDING.',
    130: 'tkill namespace-local TID lookup, credentials, init protection, private thread queue and SI_TKILL sender identity; stop/continue group effects.',
    131: 'tgkill namespace-local TGID/TID checks, credentials, init protection, private thread queue and SI_TKILL sender identity; stop/continue group effects.',
    260: 'wait4 namespace-local PID/PGID selection and returned child ID, exit/stop/continue and WALL; current rusage fields remain zero.',
    157: 'Create guest session/process group for a non-group-leader, detach controlling tty, update shared thread group and return namespace-local SID. New PID namespace init inherits ancestor PGID/SID/tty (IDs appear as zero inside) until it calls setsid; no premature session creation at clone.',
    39: 'Guest umount2: normal EBUSY for live capabilities/submounts, MNT_DETACH subtree lifetime, UMOUNT_NOFOLLOW. CAP_SYS_ADMIN authorization; force/expire unsupported.',
    40: 'Guest private mount namespace: tmpfs, proc/sysfs/private devpts with newinstance and uid/gid/mode/ptmxmode/max, shared cgroup2 hierarchy, bind/rbind, selected remount readonly/nosuid/nodev/noexec attributes, MS_PRIVATE/REC and private-to-slave with no shared master, MS_RELATIME and MS_SILENT. Bound mount lifetime and tmpfs memory/inode quotas. Cgroup membership, hierarchical freeze/kill and pids controller fork/thread quotas; no CPU/memory/io controllers, delegation or cgroup namespaces. Net/UTS/PID namespace FD bind pins nsfs objects; mount-namespace bind remains unsupported pending cycle collection. No shared/slave event propagation, block FS/overlayfs or modern mount API.',
    41: 'Guest pivot_root between mount roots with directory/ancestry validation, old-root attachment and shared-namespace root/cwd updates. Includes same-location pivot_root(dot,dot) stacking and retained-old-root detach. Selected private mount model.',
    51: 'Guest chroot fs.root with CAP_SYS_CHROOT, absolute symlink/dotdot handling, fork/CLONE_FS inheritance and unshare separation. Retains cwd/dirfd capabilities as Linux does. Mount/inode fs.root capability retained; complete cross-process proc root magic-link views still pending.',
    97: 'CLONE_NEWUTS, CLONE_NEWNS, CLONE_NEWPID, CLONE_FS and CLONE_FILES; transactional flag/quota checks. NEWNS implies private fs context; NEWPID changes only future children and rejects multithreaded callers/repeated unshare. Network/user/IPC namespaces remain unsupported.',
    161: 'Set current guest UTS hostname, 0..64 bytes; CAP_SYS_ADMIN in initial guest user namespace; no user namespaces yet.',
    162: 'Set current guest UTS domain name, 0..64 bytes; same CAP_SYS_ADMIN authorization as sethostname.',
    268: 'Join UTS/mount or select a PID namespace for future children through retained namespace fd; type 0 or matching CLONE flag. PID setns accepts current/descendant namespaces only. Mount setns rejects shared fs contexts. The single guest root network has net/task handles, nsfs bind and same-network setns; CLONE_NEWNET and isolated routing remain unsupported.',
    220: 'Fork/threads/resource sharing plus CLONE_NEWUTS/CLONE_NEWNS/CLONE_NEWPID. Hierarchical IDs, namespace init lifecycle, orphan reparenting, parent/child TID writes and nonleader exec. Hierarchical cgroup pids checks precede clone commit and include threads. Reject NEWNS with CLONE_FS and NEWPID with THREAD/PARENT; no NEWNET/NEWUSER/NEWIPC or clone3.',
    29: 'Selected tty/network ioctls and FIONBIO, including standard streams, dup-shared status flags, output/input backpressure and descriptor-only CLOEXEC. TIOCGPTN uses devpts-local numbering and TIOCGPTPEER follows the retained master instance across chroot/detach. Worker FIONBIO shares the same OFD atomic nonblocking update; pending byte retries observe live status; poll ignores O_NONBLOCK.',
    208: 'Selected socket options including TCP_KEEPIDLE/KEEPINTVL/KEEPCNT with Linux bounds. Native sockets use translated host options; virtual TCP uses the idle interval and retains interval/count as compatibility hints, not Linux probe/expiry timing.',
    31: 'IOPRIO_WHO_PROCESS query for current/existing virtual task; default CLASS_NONE/data 0. No host PID, priority setter, process-group or user query.',
    32: 'Per-inode shared whole-file flock arbitration with OFD-owned lifetime; dup/fork share, independent opens conflict, failed conversion drops the prior lock, last lease release unlocks without filesystem-wide scans. Eligible ordinary-file operations execute on workers after seccomp; blocking flock parks the original request on inode notifications and resumes without replaying SVC or resolving a reused FD. Full OFD retention at cohort joins preserves close/reuse, signal interruption/restart and exit lifetime; structural FD changes remain owner-side. O_PATH rejects with EBADF; no deadlock detection or distributed locks.',
    132: '24-byte AArch64 stack_t, SS_DISABLE/AUTODISARM, actual SA_ONSTACK delivery, nesting and ucontext restore; inherited by fork, cleared by exec and non-vfork CLONE_VM. 2048-byte ABI minimum; delivery still needs room for the signal frame.',
    283: 'Joined multicore checkpoint plus host GLOBAL/registered PRIVATE_EXPEDITED fences; QUERY/GET_REGISTRATIONS. Registration inherited by fork/shared by CLONE_VM, cleared by exec. No SYNC_CORE/RSEQ modes.',
    163: 'Query selected process resource limits; RLIMIT_FSIZE soft/hard is independent of storage quota and defaults to unlimited.',
    164: 'Update RLIMIT_FSIZE with hard-limit privilege checks and real write/truncate EFBIG/SIGXFSZ enforcement; other resources retain fixed selected limits.',
    261: 'Current process prlimit64 old/new preflight, including overlapping pointers; RLIMIT_FSIZE updates inherited by fork/shared by threads/preserved by exec. Other-PID changes and broader resource controls unsupported.',
    71: 'Bounded file-to-output sendfile; optional source offset, partial output and source-position updates. No zero-copy implementation.',
    118: 'Virtual SCHED_OTHER parameter set; priority must be zero, target lifetime and owner permissions checked.',
    119: 'SCHED_OTHER only; realtime and other scheduling policies explicitly unsupported.',
    120: 'Query current virtual SCHED_OTHER policy and validate target task.',
    121: 'Return virtual sched_priority zero with output preflight.',
    122: 'Per-task virtual CPU affinity, intersected with 1..32 configured CPUs and enforced by dispatch; reject empty effective masks and check owner/target permissions.',
    123: 'Return the task affinity as one 64-bit word; require at least eight output bytes. Masks are inherited across clone and preserved across exec.',
    125: 'Linux policy priority maxima; accepting a query does not implement realtime scheduling.',
    126: 'Linux policy priority minima; accepting a query does not implement realtime scheduling.',
    168: 'Assigned virtual CPU and NUMA node 0, with both output pointers checked before writing. Virtual affinity does not pin host cores.',
    213: 'Validated regular-file readahead hint; no host prefetch guarantee.',
    214: 'VM-owned break and mmap cursor shared by CLONE_VM, copied by fork and replaced only by successful exec; no syscall snapshot comparison or coordinator peer propagation. brk(0) reads the shared scalar on workers after seccomp. Growth/shrink retain mapping/quota commit boundaries and return the previous break on failure.',
    216: 'Shrink, grow, MAYMOVE and non-overlapping FIXED page-table remap; retain COW/shared backing. No zero-size alias duplication or DONTUNMAP.',
    222: 'Private and coherent shared file/anonymous mappings, checked maximum write rights and live EOF/truncation SIGBUS. Private anonymous PROT_NONE uses sparse reservations; mprotect commits within the page budget. Reservation metadata capped at 65536 intervals.',
    223: 'Validate regular-file offset/length and six Linux advice values; prefetch/eviction remains an optional hint.',
    227: 'Flush shared backing with MS_SYNC/ASYNC/INVALIDATE argument checks; no host eviction or pinning model.',
    232: 'Return residency of allocated valid page objects; inaccessible uncommitted reservations and pages beyond file EOF report zero. Absent mappings fail; output capped to the selected 512 MiB range.',
    233: 'Selected memory access/huge-page/dump hints and real private-page DONTNEED discard. No DONTFORK, FREE, REMOVE or paging model.',
    267: 'Sync the virtual filesystem selected by a valid guest descriptor.',
    279: 'Anonymous memfd with CLOEXEC/ALLOW_SEALING and four classic fcntl seals; shared mapping coherence, lifetime and write-seal busy checks. Aggregate RAM budget 128 MiB.',
    281: 'Inode-based execveat: absolute/dirfd-relative paths, AT_EMPTY_PATH, final AT_SYMLINK_NOFOLLOW, O_PATH executable references, original ELF/shebang loader, credentials and private close-on-exec table. FD script names use /dev/fd; inaccessible CLOEXEC script paths return ENOENT. Mount noexec/nosuid are enforced; full security/ptrace and cross-process proc root views remain incomplete. Ordinary exec retains an existing CLONE_FS cwd/root/umask domain while unsharing Files.',
    221: 'Inode-based execve including proc fd/exe magic links, unlinked regular files and anonymous memfd. Retain executed inode after CLOEXEC closure, separate AT_EXECFN from argv[0], reuse existing ELF/interpreter/thread teardown and credential checks. Ordinary exec retains an existing CLONE_FS cwd/root/umask domain while unsharing Files.',
    285: 'Bounded same-runtime regular-file copy with offset-pointer preflight, partial counts, overlap and append checks; no zero-copy path.',
    286: 'preadv2 selected RWF_DSYNC/SYNC flags, full ARM64 position and -1 current-position semantics; other flags unsupported.',
    287: 'pwritev2 selected RWF_DSYNC/SYNC and position semantics; RWF_APPEND/NOWAIT/HIPRI and newer flags unsupported.',
    437: 'Versioned open_how size/tail and strict O_PATH validation. NO_XDEV, NO_MAGICLINKS, NO_SYMLINKS, BENEATH and IN_ROOT checked during mount/inode traversal, including dotdot and absolute symlinks. CACHED returns EAGAIN because no I/O-free lookup guarantee exists. Namespace changes are serialized at existing syscall boundaries.',
    452: 'Mode changes with empty-path/fd and no-follow handling; symlink chmod explicitly unsupported.',
    69: 'Positioned vectored reads, bounded to 1024 iovecs and 1 MiB per transfer; full native ARM64 offset, destination preflight and unchanged shared file position.',
    70: 'Positioned vectored writes with all-input preflight, bounded transfer and existing Linux O_APPEND behavior; shared file position unchanged.',
    116: 'Session-scoped bounded runtime log; privileged READ/READ_ALL/READ_CLEAR/CLEAR and buffer size queries, independent /dev/kmsg cursors. No host kernel log or console control.',
    291: 'BASIC_STATS and virtual MNT_ID, symlink/no-follow/empty-path handling, device numbers and timestamps. No invented birth time, DIO alignment or newer optional statx fields.',
    436: 'Bounded descriptor range, CLOSE_RANGE_CLOEXEC and scheduler-mediated CLOSE_RANGE_UNSHARE with CLONE_FILES separation. Worker flags=4 marks live shared CLOEXEC metadata without closing FDs; close/UNSHARE modes retain structural lifecycle checkpoints.',
    19: 'Bounded shared event counter; semaphore/nonblocking/cloexec, overflow and fault preflight.',
    21: 'ADD/MOD/DEL, dup registration identity, level/ONESHOT and PTY/embedding-terminal, Unix sockets, pipes/FIFOs, eventfd and NETLINK_ROUTE EPOLLET with queue generations. Native TCP/UDP and timerfd/signalfd still reject ET; no nested epoll or EXCLUSIVE.',
    20: 'Guest epoll open description; no host epoll descriptor.',
    22: 'Cooperative epoll wait with timeout, temporary signal mask and EINTR restoration.',
    25: 'Selected descriptor/status operations and POSIX GETLK/SETLK/SETLKW byte-range locks; TGID ownership, split/merge, close and deadlock detection. Classic memfd GET_SEALS/ADD_SEALS, busy-map checks and shrink/grow/write enforcement. No OFD locks. Worker F_SETFL/FIONBIO share OFD O_NONBLOCK/O_APPEND atomics; F_SETFD shares per-descriptor CLOEXEC, with fork/CLONE_FILES/exec/UNSHARE domains. Eligible regular-file F_GETLK/F_SETLK use shared per-inode range objects and the common owner/worker flock ABI, with atomic conflict-and-commit. Any alias close releases process locks through the same object; blocking SETLKW/deadlock and structural FD changes still use owner lifecycle boundaries.',
    33: 'Persistent regular/FIFO/character/block inode creation with umask, ownership and CAP_MKNOD for devices. Standard null/zero/full/random/urandom/tty/ptmx/kmsg guest drivers reused by device number; unknown character/block nodes support metadata but open fails ENXIO. Private devpts allocates instance-local slave numbers; no host device access or block driver.',
    56: 'Selected openat flags including O_PATH metadata/exec references, trailing-slash semantics and named FIFO blocking/nonblocking handshake; signal interruption/restart.',
    72: 'Virtual pselect6 bounded by 256 descriptors.',
    73: 'Virtual ppoll bounded by 256 descriptors.',
    85: 'Guest timerfd, realtime/monotonic/virtual boottime; nonblocking/cloexec. Alarm clocks unsupported.',
    86: 'Relative/absolute timerfd arm/disarm, periodic expiration count and old-value preflight. CANCEL_ON_SET explicitly unsupported.',
    87: 'Timerfd interval/remaining time; shared open-description state.',
    211: 'Selected flags/iovecs; AF_UNIX SCM_RIGHTS for files, pipes, PTYs and other non-UNIX-socket open descriptions. Invalid FDs/headers fail before queueing. No UNIX-socket FD cycles or SCM_CREDENTIALS.',
    212: 'Selected receive ancillary plus AF_UNIX SCM_RIGHTS, PEEK, CMSG_CLOEXEC, control-space/FD-table truncation and shared description lifetime. No SCM_CREDENTIALS.',
    199: 'Bounded AF_UNIX stream/datagram/seqpacket pairs; dup/fork, shutdown, peek/trunc and fault preflight. SCM_RIGHTS for non-UNIX-socket open descriptions, CLOEXEC/PEEK/truncation and lifetime; no UNIX-socket in-flight GC or SCM_CREDENTIALS.',
    134: 'Selected rt_sigaction flags including musl sign-extended SA_RESETHAND, actual alternate-stack delivery, nested signal frames and synchronous CPU-fault context recovery. CLONE_SIGHAND uses one shared table; fork copies, successful exec detaches and resets caught handlers, SA_RESETHAND updates sharers directly. Query-only calls reuse the ABI on workers after seccomp; mutation/pending cleanup and job-control effects still join. No SVE/SME signal context or full realtime signal queue.',
    441: 'Timespec epoll wait; not dispatched by the pinned QEMU 10.0.13 oracle, independently checked by M6 fixtures.',
}
for number in range(5, 17):
    notes[number] = 'Bounded user.* inode xattrs: path/follow, link/nofollow and fd set/get/list/remove, binary values, size queries/ERANGE, CREATE/REPLACE, DAC/sticky/readonly checks, hardlink/unlinked identity and v4 persistence with rollback. 128 attrs/64 KiB per inode, 1 MiB per filesystem. Absent security/system attributes return ENODATA; capability/ACL writes remain EOPNOTSUPP.'
for number in (198, 200, 201, 202, 203, 204, 205, 242):
    notes[number] = notes.get(number, '') + ' Guest AF_UNIX filesystem/abstract stream and seqpacket endpoints, bounded backlog, accept4, binary names, retained socket inode lifetime, nonblocking flags and SO_PEERCRED. Named datagram delivery and SCM_CREDENTIALS remain unsupported; existing IP/Netlink subset retained.'
notes[208] += ' Unix reuse flags retained without name reuse.'
notes[209] = notes.get(209, '') + ' Unix SO_TYPE, SO_ACCEPTCONN, SO_PEERCRED connect/listen credential snapshots and selected buffer/reuse queries.'
notes[206] = notes.get(206, '') + ' NETLINK_ROUTE accepts only CAP_NET_ADMIN-authorized idempotent loopback UP, rejecting actual link/address/route mutations.'
notes[211] += notes[206]
notes[56] += ' Reopen FIFO O_PATH handles through proc with independent requested read/write endpoints, retained unlinked inode and open rendezvous.'
notes[280] = 'Guest CGROUP_DEVICE BPF subset: verified forward-only context loads, MOV/AND/RSH and equality branches; LOAD/ATTACH/DETACH/GET_FD_BY_ID/QUERY, MULTI/atomic REPLACE and inherited real device open/mknod checks. CAP_SYS_ADMIN; 4096 instructions, 128 live programs, 16 attachments/group. No maps/helpers/stack/loops/network BPF, native JIT or host BPF.'
notes[40] += ' MS_STRICTATIME overrides RELATIME; lazy tmpfs size up to 64 MiB (default 16 MiB). Empty mountable mqueue view only, mq_* calls remain unsupported. Non-root io.max permits open/read-empty for empty OCI limits, rejects throttling writes; io controller is not advertised.'
notes[56] += ' Proc oom_score_adj with per-thread-group preferences, fork copy/exec preservation, range and CAP_SYS_RESOURCE floor checks, weak task lifetime; no OOM killer or host policy changes.'
notes[88] = 'utimensat follows normal paths and honors AT_SYMLINK_NOFOLLOW including dangling symlinks; NULL path supports fd, selected NOW/OMIT and existing guest permission checks.'
for row in rows:
    number = int(row['number'])
    row['baseline_status'] = row['status']
    row['dispatch_source'] = found.get(number, '')
    row['probe_return'] = ''
    if number in found:
        row['status'] = 'implemented_subset'
    if number in notes:
        row['notes'] = notes[number]
missing = [int(row['number']) for row in rows if not row['dispatch_source']]
runner = os.getenv('TRAMES_RUNNER', str(ROOT / 'target/release/trames-run'))
with tempfile.TemporaryDirectory(prefix='trames-syscalls-') as directory:
    tmp = Path(directory)
    assembly = ['.text', '.global _start', '_start:', 'adrp x20, results', 'add x20,x20,:lo12:results']
    for i, number in enumerate(missing):
        assembly += [f'mov x8,#{number}', *[f'mov x{register},#0' for register in range(6)], 'svc #0', f'str x0,[x20,#{i * 8}]']
    assembly += ['mov x0,#1', 'mov x1,x20', f'mov x2,#{len(missing) * 8}', 'mov x8,#64', 'svc #0', 'mov x0,#0', 'mov x8,#93', 'svc #0', '.data', '.balign 8', 'results:', f'.skip {len(missing) * 8}']
    (tmp / 'probe.S').write_text('\n'.join(assembly) + '\n')
    subprocess.run([os.getenv('AARCH64_AS', 'aarch64-linux-gnu-as'), '-o', str(tmp / 'probe.o'), str(tmp / 'probe.S')], check=True)
    subprocess.run([os.getenv('AARCH64_LD', 'aarch64-linux-gnu-ld'), '-o', str(tmp / 'probe'), str(tmp / 'probe.o')], check=True)
    result = subprocess.run([runner, '--memory', str(tmp / 'probe')], capture_output=True, timeout=30)
    assert result.returncode == 0 and not result.stderr, (result.returncode, result.stderr)
    returns = struct.unpack('<' + 'q' * len(missing), result.stdout)
    assert all(value == -38 for value in returns), list(zip(missing, returns))
    for row in rows:
        if not row['dispatch_source']:
            row['probe_return'] = -38
with (OUT / (args.prefix + '-syscalls.csv')).open('w', newline='') as output:
    writer = csv.DictWriter(output, fieldnames=list(rows[0]), lineterminator='\n')
    writer.writeheader()
    writer.writerows(rows)
metadata = {
    'scope': 'Linux v6.12 native AArch64 numbered entries; entry presence is not full ABI conformance',
    'entries': len(rows),
    'statuses': dict(collections.Counter(row['status'] for row in rows)),
    'undispatched_probes_per_backend': len(missing),
    'backends': ['cached'],
    'unhandled_return': -38,
    'source_sha256': {path: hashlib.sha256((ROOT / path).read_bytes()).hexdigest() for path in (
        'runtime/crates/trames-session/src/process.rs', 'runtime/crates/trames-session/src/process_caps.rs', 'runtime/crates/trames-vfs/src/capabilities.rs', 'runtime/crates/trames-vfs/src/cgroup.rs', 'runtime/crates/trames-session/src/process_pid.rs', 'runtime/crates/trames-session/src/process_events.rs', 'runtime/crates/trames-session/src/process_signals.rs', 'runtime/crates/trames-session/src/process_compat.rs',
        'runtime/crates/trames-linux/src/state.rs', 'runtime/crates/trames-linux/src/bpf.rs', 'runtime/crates/trames-vfs/src/bpf.rs', 'runtime/crates/trames-linux/src/network.rs', 'runtime/crates/trames-linux/src/xattr.rs', 'runtime/crates/trames-linux/src/file_calls.rs',
        'runtime/crates/trames-vfs/src/events.rs', 'runtime/crates/trames-vfs/src/ipc.rs', 'runtime/crates/trames-vfs/src/xattr.rs', 'runtime/crates/trames-net/src/netlink.rs', 'runtime/crates/trames-net/src/lib.rs', 'runtime/crates/trames-vfs/src/locks.rs',
        'runtime/crates/trames-vfs/src/lib.rs', 'runtime/crates/trames-vfs/src/pseudo.rs', 'runtime/crates/trames-vfs/src/oom.rs', 'runtime/crates/trames-vfs/src/credentials.rs', 'runtime/crates/trames-vfs/src/namespace.rs', 'runtime/crates/trames-vfs/src/storage.rs',
        'runtime/crates/trames-vfs/src/kernel_log.rs', 'runtime/crates/trames-vfs/src/syscall_names.rs',
        'runtime/crates/trames-vfs/src/uring.rs', 'runtime/crates/trames-linux/src/uring.rs',
        'runtime/crates/trames-memory/src/lib.rs', 'runtime/crates/trames-memory/src/backing.rs',
        'runtime/crates/trames-memory/src/reservations.rs', 'crates/trames-core/src/lib.rs',
        'runtime/crates/trames-memory/src/cpu_memory.rs', 'runtime/crates/trames-memory/src/parallel.rs', 'runtime/crates/trames-session/src/workers.rs',
        'runtime/crates/trames-net/src/native.rs', 'runtime/crates/trames-net/src/virtualnet/sockets.rs',
        'runtime/crates/trames-vfs/src/mapped.rs', 'runtime/crates/trames-vfs/src/memfd.rs', 'runtime/crates/trames-vfs/src/executable.rs',
        'runtime/crates/trames-vfs/src/linux_namespace.rs', 'runtime/crates/trames-vfs/src/pid_namespace.rs', 'runtime/crates/trames-vfs/src/mounts.rs', 'runtime/crates/trames-net/src/direct_dns.rs',
        'runtime/crates/trames-net/src/interfaces.rs', 'runtime/crates/trames-net/src/native_icmp.rs',
        'runtime/crates/trames-vfs/src/namespace.rs', 'runtime/crates/trames-vfs/src/credentials.rs', 'runtime/crates/trames-vfs/src/inotify.rs', 'runtime/crates/trames-vfs/src/events.rs')},
}
(OUT / (args.prefix + '-syscalls.json')).write_text(json.dumps(metadata, indent=2) + '\n')
print(json.dumps({key: value for key, value in metadata.items() if key != 'source_sha256'}))
