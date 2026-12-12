#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Package original QA logs once after execution, with streaming SHA-256.

Never traverse registries or archive VM images/build trees. Raw upstream QPA/XML
and their plans/results remain exact. Fast ZIP compression avoids per-case I/O.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import time
import zipfile


def package(sources,output):
    allowed={'.qpa','.xml','.log','.stdout','.stderr'}
    names={'plan.json','results.json','summary.json','input.json'}
    ignored={'registry','environments','store','build','.git'}
    def evidence_files(root):
        for parent, directories, files in os.walk(root):
            base=Path(parent)
            directories[:]=sorted(d for d in directories if d.lower() not in ignored
                and 'private' not in d.lower() and not (base/d).is_symlink()
                and (base/d).resolve().is_relative_to(root))
            for filename in sorted(files):
                yield base/filename
    manifest=dict(schema_version=1,sources={},files={});started=time.monotonic();total=0
    output=Path(output).resolve()
    if output.exists():raise ValueError('refusing to overwrite an existing evidence archive')
    output.parent.mkdir(parents=True,exist_ok=True)
    with zipfile.ZipFile(output,'w',zipfile.ZIP_DEFLATED,compresslevel=1) as archive:
        for label,directory in sources.items():
            if not re.fullmatch('[A-Za-z0-9_-]+',label):raise ValueError('invalid evidence source label')
            root=Path(directory).resolve()
            if not root.is_dir():raise ValueError('missing original QA output directory')
            manifest['sources'][label]=str(root)
            for path in evidence_files(root):
                relative=path.relative_to(root)
                if any(part.lower() in ignored for part in relative.parts) or 'private' in path.name.lower():continue
                if not path.is_file() or path.is_symlink() or not path.resolve().is_relative_to(root):continue
                if path.suffix not in allowed and path.name not in names:continue
                name=label+'/'+relative.as_posix();digest=hashlib.sha256();size=0
                with path.open('rb') as source,archive.open(name,'w',force_zip64=True) as target:
                    while True:
                        chunk=source.read(1024*1024)
                        if not chunk:break
                        target.write(chunk);digest.update(chunk);size+=len(chunk)
                total+=size;manifest['files'][name]=dict(sha256=digest.hexdigest(),bytes=size)
        if not manifest['files']:raise ValueError('no original evidence files selected')
        manifest.update(uncompressed_bytes=total,packaging_seconds=round(time.monotonic()-started,2),scope='Original post-run logs only; no VM images, registry copies, build trees or private plans. Each file hashed in the same streaming pass that archives it.')
        archive.writestr('evidence-manifest.json',json.dumps(manifest,indent=2)+'\n')
    digest=hashlib.sha256()
    with output.open('rb') as stream:
        for chunk in iter(lambda:stream.read(1024*1024),b''):digest.update(chunk)
    receipt=dict(archive=str(output),sha256=digest.hexdigest(),files=len(manifest['files']),bytes=output.stat().st_size,uncompressed_bytes=total,seconds=round(time.monotonic()-started,2))
    output.with_suffix('.json').write_text(json.dumps(receipt,indent=2)+'\n')
    return receipt


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--source',action='append',required=True,help='LABEL=existing QA output directory');p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    sources={}
    for value in a.source:
        label,separator,path=value.partition('=')
        if not separator or label in sources:p.error('unique LABEL=directory entries required')
        sources[label]=path
    print(json.dumps(package(sources,a.output)))


if __name__=='__main__':main()
