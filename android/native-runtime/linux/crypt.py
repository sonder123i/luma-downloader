"""Rebuild ctypes extensions with the previously audited per-module NDK flags."""
import json,subprocess,tarfile,sys,hashlib
from pathlib import Path
base=Path.cwd()
cc=base/'tools/android-ndk-r28c/toolchains/llvm/prebuilt/linux-x86_64/bin/clang'
config=Path('/mnt/e/link/android/native-runtime/modules.json')
recipe=json.loads(config.read_bytes())
src=Path('src/pycryptodomex.tgz')
if hashlib.sha256(src.read_bytes()).hexdigest()!=recipe['source_sha256']:raise ValueError('source')
for run in sys.argv[1:]:
 work=base/run/'crypto'
 work.mkdir(exist_ok=True)
 with tarfile.open(src) as t:
  for m in t:
   if m.isfile() and m.name.startswith('pycryptodomex-3.23.0/src/'):
    target=work/Path(m.name).relative_to('pycryptodomex-3.23.0')
    if not target.resolve().is_relative_to(work.resolve()):raise ValueError(m.name)
    target.parent.mkdir(parents=True,exist_ok=True)
    target.write_bytes(t.extractfile(m).read())
 for a,mods in recipe['modules'].items():
  for mod,info in mods.items():
   target=base/run/a/'out/site-packages'/mod
   target.parent.mkdir(parents=True,exist_ok=True)
   subprocess.run([cc,*info['args']],cwd=work,check=True,timeout=60)
   target.write_bytes((work/'module.so').read_bytes())
  print(run,a,len(mods),flush=True)
