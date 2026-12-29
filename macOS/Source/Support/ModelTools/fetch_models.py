#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-CheeseOCR-Free-Distribution-1.0
"""Fetch and verify the 18 original Paddle inference files for Cheese-ocr-V1.
The size/SHA256 manifest is a subset of GPU源码与权重/runtime-files.json.
Usage: python3 fetch_models.py [--check] [--output DIR] [--jobs 3]
Only the three regular inference files are copied from an archive. Each file is
verified against the Cheese manifest before it can enter the target directory.
"""
import argparse
import concurrent.futures
import hashlib
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path
ROOT = Path(__file__).resolve().parent
MANIFEST = json.loads((ROOT / 'models-v1.json').read_text(encoding='utf-8'))
BOS = 'https://paddle-model-ecology.bj.bcebos.com/paddlex/official_inference_model/paddle3.0.0'
HF = 'https://huggingface.co/PaddlePaddle'
NAMES = {'inference.pdiparams', 'inference.json', 'inference.yml'}

def valid(file, spec):
    size, wanted = spec
    if file.is_symlink() or not file.is_file() or file.stat().st_size!=size: return False
    sha=hashlib.sha256()
    with file.open('rb') as src:
        for part in iter(lambda:src.read(1024*1024),b''): sha.update(part)
    return sha.hexdigest()==wanted

def fetch(url,target,limit):
    if target.is_symlink(): raise ValueError('invalid download path')
    cmd=['curl', '--disable','--silent','--show-error','--fail','--location','--proto','=https',
         '--proto-redir','=https','--connect-timeout','20','--speed-limit','8192',
         '--speed-time','75','--max-time','1800','--max-filesize',str(limit),
         '--retry','3','--retry-delay','2','--continue-at','-','--output',str(target),url]
    subprocess.run(cmd,check=True)

def publish(file, dest, spec):
    if not valid(file,spec):
        file.unlink(missing_ok=True)
        raise ValueError('unexpected SHA-256 or size for '+str(dest))
    os.replace(file,dest)

def ensure(model,out,check):
    if not re.fullmatch(r'[A-Za-z0-9_-]+',model) or set(MANIFEST[model]) != NAMES:
        raise ValueError('invalid model manifest')
    dest=out/model
    info=MANIFEST[model]
    if dest.is_symlink(): raise ValueError('invalid model folder')
    missing=[name for name,spec in info.items() if not valid(dest/name,spec)]
    if missing and check: raise ValueError('missing or invalid '+model+': '+', '.join(missing))
    if missing:
        dest.mkdir(parents=True,exist_ok=True)
        cache=dest.parent/'.downloads'
        if cache.is_symlink(): raise ValueError('invalid cache folder')
        cache.mkdir(parents=True,exist_ok=True,mode=0o700)
        archive=cache/(model+'_infer.tar')
        print('downloading',model,flush=True)
        try:
            fetch(f'{BOS}/{model}_infer.tar',archive,sum(v[0] for v in info.values())+1024*1024)
            with tarfile.open(archive,'r:') as tf:
                for m in tf:
                    name=pathlib.PurePosixPath(m.name).name
                    if name not in missing or not m.isfile() or m.size!=info[name][0]: continue
                    tmp=cache/(model+'-'+name+'.tmp')
                    tmp.unlink(missing_ok=True)
                    with tf.extractfile(m) as src, tmp.open('xb') as dst:
                        shutil.copyfileobj(src,dst,1024*1024)
                    publish(tmp,dest/name,info[name])
                    missing.remove(name)
            archive.unlink()
        except (OSError,ValueError,subprocess.CalledProcessError,tarfile.TarError) as error:
            print(model,'BOS archive issue:',error,flush=True)
        for name in missing:
            tmp=cache/(model+'-'+name+'.hf')
            fetch(f'{HF}/{model}/resolve/main/{name}',tmp,info[name][0])
            publish(tmp,dest/name,info[name])
    if not all(valid(dest/n,spec) for n,spec in info.items()): raise ValueError('incomplete '+model)
    print('verified',model,flush=True)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output',type=Path,default=ROOT.parent/'PaddleModels')
    p.add_argument('--check',action='store_true',help='offline file integrity check')
    p.add_argument('--jobs',type=int,default=3)
    args=p.parse_args()
    failed=False
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(6,max(1,args.jobs))) as pool:
        tasks=[pool.submit(ensure,model,args.output,args.check) for model in MANIFEST]
        for f in concurrent.futures.as_completed(tasks):
            try: f.result()
            except Exception as e:
                print(e,file=sys.stderr)
                failed=True
    if failed: sys.exit(1)
    if not args.check:
        try: (args.output/'.downloads').rmdir()
        except OSError: pass
    print('OK:',len(MANIFEST),'models,',sum(len(v) for v in MANIFEST.values()),'files,',sum(v[0] for m in MANIFEST.values() for v in m.values()),'bytes.')
if __name__=='__main__': main()
