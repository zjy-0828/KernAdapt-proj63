#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Offline identity binding. No archived executable is run or installed."""
from pathlib import Path
import gzip
import hashlib
import re
import struct
import tempfile
import zlib
from archive import SOURCE,unpack,sha
from receipt import require,read

ROOT=Path(__file__).resolve().parents[3]
HERE=Path(__file__).resolve().parent


def digest(b):
    return hashlib.sha256(b).hexdigest()


def initramfs(buf):
    files={}
    at=0
    while at<len(buf):
        require(buf[at:at+6]==b'070701','newc initrd required')
        fields=[int(buf[at+i:at+i+8],16) for i in range(6,110,8)]
        size,n=fields[6],fields[11]
        at+=110
        require(n>0 and buf[at+n-1]==0,'cpio filename')
        name=buf[at:at+n-1].decode().lstrip('/')
        at=(at+n+3)&~3
        if name=='TRAILER!!!':
            require(not any(buf[at:]),'unexpected extra cpio content')
            return files
        require(name not in files and len(buf)>=at+size,'cpio truncation or repeated entry')
        files[name]=buf[at:at+size]
        at=(at+size+3)&~3
    raise ValueError('initrd trailer missing')


def embedded_program(loader):
    # ELF64 relocatable EM_BPF object inside the userspace skeleton's .rodata.
    matches=[]
    for m in re.finditer(b'\x7fELF\x02\x01',loader):
        candidate=loader[m.start():]
        if struct.unpack_from('<HH',candidate,16)!=(1,247):
            continue
        sections,=struct.unpack_from('<Q',candidate,40)
        size,count=struct.unpack_from('<HH',candidate,58)
        require(size==64 and count>0 and sections+size*count<=len(candidate),'section table')
        matches.append((m.start(),candidate[:sections+size*count]))
    require(len(matches)==1,'one embedded program object expected')
    return matches[0]


def ikconfig(boot):
    # x86 setup header. The lab uses the gzip kernel compressor on every arm.
    require(boot[0x202:0x206]==b'HdrS','not an x86 boot image')
    offset,size=struct.unpack_from('<II',boot,0x248)
    at=(1+boot[0x1f1])*512+offset
    payload=zlib.decompress(boot[at:at+size],31)
    start=payload.index(b'IKCFG_ST\x1f\x8b')+8
    end=payload.index(b'IKCFG_ED',start)
    return zlib.decompress(payload[start:end],31)


def userspace(inp,folder,names):
    old=initramfs((folder/'guest.cpio').read_bytes())
    require(set(old)==set(names) and {k for k,v in old.items() if names[k]!=v}=={'bin/scx_lockcoop'},
            'unexpected difference between initramfs images')
    notes=folder/'ubuntu'
    unpack(inp/'ubuntu-notices.tar.xz',notes)
    packages=read(inp/'ubuntu.json')
    verify_files={k for k,v in names.items() if v and k not in ('init','bin/scx_lockcoop')}
    require(set(packages)=={'busybox-static','libc6','libelf1','zlib1g'},'package inventory')
    for pkg,p in packages.items():
        require(p['architecture']=='amd64' and p['copyright']==pkg+'-copyright' and
                sha(notes/p['copyright'])==p['copyright_sha256'],'notice '+pkg)
        src=p['source']
        require(src.isalnum(),'source name')
        prefix='https://archive.ubuntu.com/ubuntu/pool/main/'+src[0]+'/'+src+'/'
        desc,*rest=p['source_files']
        dsc=notes/Path(desc['url']).name
        require(desc['url']==prefix+dsc.name and sha(dsc)==desc['sha256'] and
                dsc.stat().st_size==desc['size'],'source description '+pkg)
        text=dsc.read_text()
        require(f'Source: {src}\n' in text and 'Version: '+p['source_version']+'\n' in text,
                'source version '+pkg)
        sums=[dict(url=prefix+f,sha256=h,size=int(n))
              for h,n,f in re.findall(r'^ ([0-9a-f]{64}) (\d+) (\S+)$',text,re.M)]
        require(len(sums)>=2 and sums==rest,'source hashes '+pkg)
        for item in p['files']:
            k=item['guest']
            require(k in verify_files and len(names[k])==item['bytes'] and
                    digest(names[k])==item['sha256'],'unmatched runtime file '+k)
            verify_files.remove(k)
    require(not verify_files,'incomplete userspace inventory')
    print('Both initramfs images: five Ubuntu payloads, four source lists and notices match')


def audit(folder,qualified):
    inp=SOURCE/'inputs'
    env=SOURCE/'qualification'
    # Three kernel binaries and their BTF headers are unchanged. Store only
    # the new initramfs in this round, and pin the common bytes separately.
    unpack(SOURCE/'first-run/inputs/guest-files.tar.gz',folder)
    expected={k:h for h,k in (line.split() for line in (inp/'current.sha256').read_text().splitlines())}
    archive=gzip.decompress((inp/'guest.cpio.gz').read_bytes())
    names=initramfs(archive)
    userspace(inp,folder,names)
    loader=names['bin/scx_lockcoop']
    at,program=embedded_program(loader)
    require(names['init']==(HERE/'init').read_bytes(),'unmatched init')
    for name,b in (('guest.cpio',archive),('bpf/scx_lockcoop',loader),('bpf/scx_lockcoop.bpf.o',program)):
        require(digest(b)==expected[name],name)
    printed={}
    for line in (env/'loader.sha256').read_text().splitlines():
        h,path=line.split()
        if '/src/lockcoop/' in path:
            require(sha(ROOT/'src/lockcoop'/path.split('/src/lockcoop/')[1])==h,'changed scheduler source')
        else:
            printed[Path(path).name]=h
    require(printed['scx_lockcoop']==digest(loader) and printed['scx_lockcoop.bpf.o']==digest(program),
            'compilation record mismatch')
    print('ELF in loader at',at,len(program),'bytes',digest(program))
    require(sha(folder/'diag-current-header.h')==expected['bpf/build/include/vmlinux.h']
            and printed['vmlinux']==expected['diag/vmlinux'],'BTF header or kernel drift')
    for v in ('diag','measure','off'):
        name=v+'-current-header.h'
        require(sha(folder/name)==expected[name],'BTF provenance')
    print('Compilation BTF and current diagnostic BTF agree byte-for-byte')
    pins={'scx_lockcoop':digest(loader),'scx_lockcoop.bpf.o':digest(program),'guest.cpio':digest(archive)}
    images={}
    for variant in ('diag','measure','off'):
        name=variant+'/arch/x86/boot/bzImage'
        bs=(folder/name).read_bytes()
        config=ikconfig(bs)
        require(digest(bs)==expected[name] and config==(env/(variant+'.config')).read_bytes(),
                'embedded kernel configuration drift '+variant)
        images[variant]={'bzImage':digest(bs),'.config':digest(config),**pins}
        print('Boot header + embedded configuration verified',variant,digest(bs))
    for sub in ('qa3','pilotB'):
        for key in read(qualified/sub/'plan.json'):
            ident=read(qualified/sub/key/'identity.json')
            files={Path(k).name:v for k,v in ident['sha256'].items()}
            require(all(files[k]==v for k,v in images[ident['flavor']].items()),'collection mismatch '+key)
    plans=list((SOURCE/'registration').glob('*/plan.json'))
    for p in plans:
        data=read(p)
        require(all(data['artifacts'][k]==v for k,v in images['measure'].items()),'registered artifact mismatch')
    print('Checked',len(plans),'plans and all qualification boots')


if __name__=='__main__':
    import sys
    with tempfile.TemporaryDirectory() as tmp:
        audit(Path(tmp)/'sealed',Path(sys.argv[1]))
