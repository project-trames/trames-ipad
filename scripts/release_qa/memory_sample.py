# SPDX-License-Identifier: GPL-3.0-or-later
"""Read-only 1 Hz native RSS samples; no precision timers or memory trimming."""
import ctypes
import json
import os
from pathlib import Path
import plistlib
import re
import struct
import subprocess
import threading
import time


class Sampler:
    def __init__(self,target):
        self.target=target;self.samples=[];self.errors=[];self.cpu=0.;self.event=threading.Event();self.handle=None
        rows=json.loads(subprocess.check_output(target['inspect_argv']));rows=rows['environments'] if isinstance(rows,dict) else rows
        row=next(r for r in rows if r.get('config',{}).get('environment',{}).get('name',r.get('name'))==target['environment'])
        self.started=time.monotonic();self.platform=target['platform']
        if self.platform=='windows':
            owner=json.loads((Path(row['path'])/'owner.json').read_text());self.pid=owner['pid']
            kernel=ctypes.WinDLL('kernel32',use_last_error=True);self.kernel=kernel
            kernel.OpenProcess.argtypes=[ctypes.c_uint32,ctypes.c_int,ctypes.c_uint32];kernel.OpenProcess.restype=ctypes.c_void_p
            kernel.CloseHandle.argtypes=[ctypes.c_void_p]
            self.handle=kernel.OpenProcess(0x410,False,self.pid)
            if not self.handle:raise OSError(ctypes.get_last_error(),'OpenProcess memory sample')
            kernel.QueryFullProcessImageNameW.argtypes=[ctypes.c_void_p,ctypes.c_uint32,ctypes.c_wchar_p,ctypes.POINTER(ctypes.c_uint32)]
            path=ctypes.create_unicode_buffer(32768);length=ctypes.c_uint32(len(path))
            if not kernel.QueryFullProcessImageNameW(self.handle,0,path,ctypes.byref(length)) or Path(path.value).resolve()!=Path(target['cli']).resolve():
                kernel.CloseHandle(self.handle);self.handle=None;raise ValueError('resident process identity differs')
            class Counters(ctypes.Structure):
                _fields_=[('cb',ctypes.c_uint32),('faults',ctypes.c_uint32)]+[(name,ctypes.c_size_t) for name in ['peak_rss','rss','peak_paged','paged','peak_nonpaged','nonpaged','pagefile','peak_pagefile','private']]
            api=ctypes.WinDLL('psapi',use_last_error=True).GetProcessMemoryInfo;api.argtypes=[ctypes.c_void_p,ctypes.POINTER(Counters),ctypes.c_uint32]
            def rss():
                c=Counters();c.cb=ctypes.sizeof(c)
                if not api(self.handle,ctypes.byref(c),c.cb):raise OSError(ctypes.get_last_error(),'GetProcessMemoryInfo')
                return c.rss
            self.rss=rss
        elif self.platform=='macos':
            identity=row['config']['environment']['uuid'];plist=Path(target['data_root'])/'services'/(identity+'.plist')
            label=plistlib.loads(plist.read_bytes())['Label']
            text=subprocess.check_output(['/bin/launchctl','print','gui/'+str(os.getuid())+'/'+label]).decode()
            self.pid=int(re.search(r'^\s*pid = (\d+)$',text,re.M).group(1))
            lib=ctypes.CDLL('/usr/lib/libproc.dylib',use_errno=True)
            lib.proc_pidpath.argtypes=[ctypes.c_int,ctypes.c_void_p,ctypes.c_uint32];lib.proc_pidpath.restype=ctypes.c_int
            path=ctypes.create_string_buffer(4096)
            if lib.proc_pidpath(self.pid,path,len(path))<=0 or Path(os.fsdecode(path.value)).resolve()!=Path(target['cli']).resolve():raise ValueError('resident process identity differs')
            # macOS SDK sys/proc_info.h: proc_taskinfo is 6*u64 + 12*i32.
            lib.proc_pidinfo.argtypes=[ctypes.c_int,ctypes.c_int,ctypes.c_uint64,ctypes.c_void_p,ctypes.c_int];lib.proc_pidinfo.restype=ctypes.c_int
            def rss():
                buf=ctypes.create_string_buffer(96)
                if lib.proc_pidinfo(self.pid,4,0,buf,len(buf))!=96:raise OSError(ctypes.get_errno(),'proc_pidinfo')
                return struct.unpack_from('=Q',buf.raw,8)[0]
            self.rss=rss
        else:raise ValueError('native memory sampling is only bound for Windows/Mac')
        self.sample();self.thread=threading.Thread(target=self.loop,daemon=True);self.thread.start()

    def sample(self):
        started=time.thread_time()
        try:self.samples.append(dict(seconds=round(time.monotonic()-self.started,2),rss_bytes=self.rss()))
        except (OSError,ValueError) as error:self.errors.append(repr(error))
        self.cpu+=time.thread_time()-started

    def loop(self):
        while not self.event.wait(1.):self.sample()

    def close(self):
        self.event.set();self.thread.join(timeout=3)
        if self.handle is not None:self.kernel.CloseHandle(self.handle);self.handle=None

    def finish(self):
        closed_at=len(self.samples);time.sleep(20);self.close()
        before=self.samples[:closed_at];after=self.samples[closed_at:]
        baseline=before[0]['rss_bytes'] if before else 0
        peak=max((r['rss_bytes'] for r in before),default=0)
        final=min((r['rss_bytes'] for r in after[-5:]),default=peak)
        threshold=16*1024*1024
        return dict(pid=self.pid,interval_seconds=1,after_close_seconds=20,sampler_cpu_ms=round(self.cpu*1000,1),
                    sampler_clock_note='Thread CPU accounting; a rounded zero means below reporting resolution, not zero overhead.',
                    baseline_rss_bytes=baseline,peak_rss_bytes=peak,after_close_rss_bytes=final,samples=self.samples,errors=self.errors,
                    assertions=dict(memory_peak_observed=not self.errors and peak>=baseline+threshold,memory_declined=not self.errors and bool(after) and final<=peak-threshold),
                    scope='Read-only native resident RSS at 1 Hz; observe >=16 MiB real growth and decline in a 20-second post-close window. No working-set trim/cache purge or long-term leak claim.')
