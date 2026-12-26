#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Restore the exact full reference into a new sibling directory, leaving the reader's copy intact."""
import argparse
import os
from pathlib import Path
import subprocess
import sys

BASE = '4050469ad89c1dd1e6d22476fc345b208320c883'
HEAD = '9c2e6b42fbfa83317f18ac661c882540072e87db'
TREE = '001438bd61f7f68c66e665b2cad66eb75bc2692c'
SOURCE = 'https://github.com/zjy-0828/proj63-KernAdapt-PI.git'
HERE = Path(__file__).resolve().parents[1]

def main():
    ap = argparse.ArgumentParser(description=__doc__)
    origin = ap.add_mutually_exclusive_group(required=True)
    origin.add_argument('--bundle', type=Path, help='local complete Git bundle')
    origin.add_argument('--github', action='store_true', help='explicitly download pinned history from GitHub')
    origin.add_argument('--repo', type=Path, help='existing local Git checkout with the public base or full revision')
    ap.add_argument('output', type=Path, help='new directory outside this checkout')
    a = ap.parse_args()
    if sys.platform == 'win32':
        ap.error('Use Linux or WSL on a filesystem with symlinks and POSIX modes.')
    dest = a.output.resolve()
    if dest.is_relative_to(HERE) or dest.exists() or a.output.is_symlink():
        ap.error('Choose a new directory outside this checkout. No overwrite allowed.')
    if a.bundle and not a.bundle.is_file():
        ap.error('Full bundle not found')
    if a.repo and not a.repo.is_dir():
        ap.error('Local checkout not found')
    env = {k:v for k,v in os.environ.items() if not k.startswith('GIT_')}
    env.update(GIT_TERMINAL_PROMPT='0', GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull,
               GIT_ALLOW_PROTOCOL='file:https' if a.github else 'file')
    dest.mkdir()
    def git(*args):
        return subprocess.check_output(['git','-c','core.autocrlf=false','-c','core.symlinks=true',
                                        '-c','core.hooksPath=/dev/null',*args],cwd=dest,env=env).strip()
    git('init','-q')
    def fetch(source, ref):
        git('fetch','--quiet','--no-tags','--no-recurse-submodules',str(source),ref)
    if a.bundle:
        fetch(a.bundle.resolve(),'HEAD')
    else:
        fetch(SOURCE if a.github else a.repo.resolve(),BASE)
        if git('rev-parse','FETCH_HEAD').decode() != BASE:
            raise SystemExit('Unexpected public base')
        fetch(HERE/'docs'/'review-docs.bundle','refs/heads/review/gitlab-1224')
    if (git('rev-parse','FETCH_HEAD').decode()!=HEAD or
        git('rev-parse','FETCH_HEAD^').decode()!=BASE or
        git('rev-parse','FETCH_HEAD^{tree}').decode()!=TREE):
        raise SystemExit('Revision or tree mismatch. Stopped before checkout.')
    git('fsck','--full','--no-dangling',HEAD)
    git('checkout','-q','--detach',HEAD)
    if git('status','--porcelain') or git('rev-list','--count','HEAD') != b'581':
        raise SystemExit('Full history or working tree check failed')
    print('Full review checkout:',dest)
    print('HEAD',HEAD,'(581 commits). Run full checks in that directory.')
if __name__=='__main__':
    main()
