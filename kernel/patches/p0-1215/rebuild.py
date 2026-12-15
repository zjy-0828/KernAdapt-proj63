"""Only writes to a fresh build directory or transient sparse check tree."""
from pathlib import Path
import argparse, hashlib, os, sys, subprocess as sp, tempfile, json, platform
ROOT=Path(__file__).resolve().parent
REV="2b35893a962987959c99762af96886c0fe455393"
TAR="9106a4605da9e31ff17659d958782b815f9591ab308d03b0ee21aad6c7dced4b"
CFG="4ec05c985c44f00b3c52ac8dfcd01ec1273e843da4eddf218e1ea75bb436c1e3"
GEN="b7fecd25c9c75bb7ec21e82fd28c1e0ae5cf7b11915991e666bd4bb510b00cc5"
BIN="arch/x86/boot/bzImage"
FILESET=(BIN,"usr/gen_init_cpio","vmlinux",".config")

def need(ok, why):
    if not ok: raise ValueError(why)

def digest(f):
    with f.open("rb") as fp:
        return hashlib.file_digest(fp,"sha256").hexdigest()

def listing(name):
    pairs=[l.split("  ",1) for l in (ROOT/name).read_text().splitlines()]
    m={k:v for v,k in pairs}
    need(len(m)==len(pairs) and all(not Path(p).is_absolute() and ".." not in Path(p).parts for p in m),"invalid index")
    return m

def check(d,name):
    for p,h in listing(name).items():
        f=d/p
        need(f.is_file() and not f.is_symlink() and digest(f)==h,"digest "+p)

def inputs(repo):
    env=dict(os.environ,GIT_NO_LAZY_FETCH="1",GIT_TERMINAL_PROMPT="0")
    cmd=["git","--no-replace-objects","-C",repo,"-c","protocol.allow=never"]
    tree=sp.check_output([*cmd,"rev-parse","--verify",REV+"^{commit}"],env=env).decode().strip()
    need(tree==REV,"pinned local commit")
    series=[]
    for i,(name,h) in enumerate(listing("patches.sha256").items()):
        if i<2:
            data=sp.check_output([*cmd,"show",REV+":patches/proj63/"+name],env=env)
        else:
            data=(ROOT/name).read_bytes()
        need(hashlib.sha256(data).hexdigest()==h,name)
        series.append(data)
    need(len(series)==5,"five patches required")
    return series

def stage(archive,wd,series,sparse):
    pre=listing("preimage.sha256")
    post=listing("postimage.sha256")
    need(len(pre)==17 and len(post)==28 and pre.keys()<=post.keys(),"source map")
    cmd=["tar","-xJf",archive,"-C",wd,"--no-same-owner"]
    if sparse: cmd+=["--no-recursion",*["linux-6.18/"+p for p in pre]]
    sp.run(cmd,check=True)
    src=wd/"linux-6.18"
    check(src,"preimage.sha256")
    for p in set(post)-set(pre):
        need(not os.path.lexists(src/p),p)
    series_map=listing("patches.sha256")
    for data,h in zip(series,series_map.values(),strict=True):
        need(hashlib.sha256(data).hexdigest()==h,"patch order")
        sp.run(["patch","-p1","--batch","-N","--fuzz=0","--no-backup-if-mismatch"],input=data,cwd=src,check=True)
    check(src,"postimage.sha256")
    print("PASS source: 17 inputs, five patches and 28 outputs",flush=True)
    return src

def imageproof(img):
    import struct, gzip, io
    need(img[510:512]==b"\x55\xaa" and img[514:518]==b"HdrS","x86 header")
    p,n=struct.unpack_from("<II",img,0x248)
    off=(1+(img[0x1f1] or 4))*512+p
    need(struct.unpack_from("<H",img,0x206)[0]>=0x208 and p and n>0 and off+n<=len(img),"framing")
    gz=img[off:off+n]
    with gzip.GzipFile(fileobj=io.BytesIO(gz),mode="rb") as fp:
        raw=fp.read((128<<20)+1)
    need(len(raw)<=(128<<20) and raw[:6]==b"\x7fELF\x02\x01" and raw[18:20]==b"\x3e\x00","x86-64 ELF")
    for m in [b"P63RW_BEGIN pi=%d",b"P63TL_BEGIN pi=%d control=%d",b"P63TR_START pi=%d slot_pi=%d cpus=6"]:
        need(m in raw,"missing fixture")
    return gz,raw

def build(wd,src):
    obj=wd/"obj"
    obj.mkdir()
    need(not any(obj.iterdir()),"non-empty O=")
    env=dict(PATH=os.environ["PATH"],LC_ALL="C",CCACHE_DISABLE="1",KBUILD_BUILD_USER="team",
             KBUILD_BUILD_HOST="isolated",HOME=str(wd),TMPDIR=str(wd))
    for t in "gcc ld make flex bison bc pahole".split():
        print(sp.check_output([t,"--version"],env=env).decode().splitlines()[0])
    (obj/".config").write_bytes((ROOT/"both.config").read_bytes())
    make=["make","-C",src,"O="+str(obj),"-j4"]
    sp.run([*make,"olddefconfig"],env=env,check=True)
    need(digest(obj/".config")==CFG,"effective config differs; stop before linking")
    with (wd/"build.log").open("xb") as fp:
        sp.run([*make,"bzImage"],env=env,check=True,stdout=fp,stderr=sp.STDOUT)
    import re
    need(not re.search(rb"warning:|error:|fatal:|undefined reference|No rule to make",(wd/"build.log").read_bytes(),re.I),"inspect build.log")
    check(src,"postimage.sha256")
    sums={name:digest(obj/name) for name in FILESET}
    need(sums[".config"]==CFG and sums["usr/gen_init_cpio"]==GEN,"config or generator changed")
    gz,elf=imageproof((obj/BIN).read_bytes())
    c=obj/"arch/x86/boot/compressed"
    need(gz==(c/"vmlinux.bin.gz").read_bytes() and elf==(c/"vmlinux.bin").read_bytes(),"linked payload mismatch")
    symbols=sp.check_output(["nm","--defined-only",obj/"vmlinux"],env=env,text=True).splitlines()
    for s in ("__proj63_init_rwsem_reader_bank mutex_lock_nested proj63_thread_down_write proj63_thread_read_lock "
              "proj63_thread_read_unlock proj63_thread_write_lock proj63_thread_write_unlock ww_mutex_lock").split():
        need(sum(line.endswith(" T "+s) for line in symbols)==1,"symbol "+s)
    (wd/"artifacts.json").write_text(json.dumps(sums,indent=2)+"\n")
    print("PASS build ONLY; independently approve these digests before guest tests:",sums)

if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("action",choices=["check","build"])
    ap.add_argument("repo",type=Path)
    ap.add_argument("linux_tar",type=Path)
    ap.add_argument("fresh",nargs="?",type=Path)
    a=ap.parse_args()
    os.umask(0o077)
    os.environ["LC_ALL"]="C"
    for key in ("TAR_OPTIONS","PATCH_VERSION_CONTROL","POSIXLY_CORRECT","GIT_DIR","GIT_WORK_TREE"):
        os.environ.pop(key,None)
    check(ROOT,"SHA256SUMS")
    need(digest(ROOT/"both.config")==CFG and digest(a.linux_tar)==TAR,"config/archive digest")
    patches=inputs(a.repo.resolve())
    if a.action=="check":
        need(a.fresh is None,"no output directory for sparse check")
        with tempfile.TemporaryDirectory() as t:
            stage(a.linux_tar.resolve(),Path(t),patches,True)
        print("Sparse files only. Not a kernel build.")
    else:
        need(a.fresh is not None and platform.machine()=="x86_64" and sys.platform=="linux","Linux x86_64 and a new path required")
        need(not os.path.lexists(a.fresh),"fresh path required")
        w=a.fresh.resolve()
        need(not any(ch.isspace() for ch in str(w)) and not w.is_relative_to(ROOT),"clean sibling path, no spaces")
        w.mkdir()
        build(w,stage(a.linux_tar.resolve(),w,patches,False))

