# Independent Ubuntu runtime for the rwsem live demonstration

The normal Make targets passed in a fresh no-local clone at 90a20de5268b16f5921cef6da41301fdf91ecf0e. The offline replay accepted nine functional and eighteen latency boots. A new live boot under QEMU 6.2.0 completed with exit 0 and clean shutdown. The original verifier identified the ordinary FIFO owner and waiter, donation and restoration, a selected reader guard, 258 actual writer slice additions and a 32,405,740 ns post-cancellation window with no new slices. This is an independent software environment on the same x86-64 WSL host; no second physical host is claimed.

The single outward-facing reproduction command from the checkout is:

```sh
env -i PATH=/usr/bin:/bin bash tests/proj63/route-stage3/clean-jammy.sh "$PWD" /tmp/rwsem-jammy-fresh-$(date +%s%N)
```

The output directory must be new. The host needs standard Ubuntu 22.04 amd64 userland (bash, coreutils, tar/gzip, git, make, Python 3, curl, APT, dpkg-deb, gpgv, util-linux, the Ubuntu archive keyring and CA certificates), outbound Ubuntu mirror access and six allowed CPUs. The measured run uses CPUs 16–21. By default the script chooses the first six allowed by the process affinity. Pass PROJ63_DEMO_CPUS alongside PATH in the command to override them. The host kernel provides syscalls and QEMU TCG needs no KVM. No root privileges, system installation, Docker, host QEMU, existing initrd build lab, home caches or private registry are used. The checkout supplies the project and Git objects only. Signed package acquisition uses the stable Jammy release pocket to reproduce the requested 6.2 artifact.

An empty apt/dpkg status resolved 114 packages, including qemu-system-x86 1:6.2+dfsg-2ubuntu6 and SeaBIOS. The complete list and each deb SHA256 are in downloads.tsv. GPG verified the Ubuntu archive signature in the included InRelease (fingerprint F6ECB3762474EDA9D21B7022871920D1991BC93C). The installer checked the uncompressed Packages SHA256 against that signed release and each downloaded deb against its corresponding Packages record. A local wrapper uses the downloaded glibc loader with --inhibit-cache and both private library directories. The loader resolves all 47 dynamic dependency entries under the new runtime. The native QEMU ELF, loader, BIOS, guest inputs and all library hashes are recorded in runtime.sha256.

The first APT-only sequential downloader was stopped when superseded; it did not install or run anything. A mirror TLS error interrupted the first parallel attempt. The retry rechecked each existing file by its signed SHA256 and downloaded missing packages. A diagnostic run with ptrace recording every file syscall reached the rwsem fixture but exceeded the upstream 180-second guest watchdog while exporting output. Its complete serial, boot JSON and trace are labeled traced-attempt. The full first replay and diagnostic live syscall traces contain no path under the previous development lab. opens.txt shows the same QEMU PID opening the newly downloaded executable and BIOS and the cloned project's kernel and initrd. The untraced normal Make live invocation then passed in another empty HOME and new tmp directory using these same executable and input hashes. Its own serial is live-serial.txt.gz, distinct from the unsuccessful traced boot. Raw elapsed time under tracing has no performance interpretation.

Live guest kernel SHA256 bec72aab6fc17af3f274cada88371fe3c2d373d410d1e47288a48ab615fa8388, initrd SHA256 6e4025ddf2732ef0891fd02fdbed8920b1a8ab1e4b4abbdfb695573ff1a9d423. The original route-stage3 evidence supplies those exact bytes.

To verify the archived evidence offline, run from the repository root:

```sh
e=evidence/proj63/2026-12-08-rwsem-independent-runtime
(cd "$e" && sha256sum -c SHA256SUMS)
gpgv --keyring /usr/share/keyrings/ubuntu-archive-keyring.gpg "$e/InRelease"
python3 - "$e" <<'PY'
import gzip, hashlib, json, sys
from pathlib import Path
sys.path.insert(0,'tests/proj63/route-stage3')
import audit
d=Path(sys.argv[1])
raw=gzip.decompress((d/'live-serial.txt.gz').read_bytes())
m=json.loads((d/'live-boot.json').read_text())
assert m['exit']==0 and m['serial_sha']==hashlib.sha256(raw).hexdigest()
r=audit.inspect(raw.decode().replace('\r',''),'on','trace')
assert sum(v['actual'] for v in r['ordinary'])==258
print(len(r['fifo']),r['post_cancel_ns'])
PY
```
