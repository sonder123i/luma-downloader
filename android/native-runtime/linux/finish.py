from pack import *
import subprocess,re
from pathlib import Path
abis={'arm64-v8a':183,'armeabi-v7a':40,'x86':3,'x86_64':62}
def check(p,a):
 b=p.read_bytes()
 if b[:4]!=b'\x7fELF' or int.from_bytes(b[18:20],'little')!=abis[a]:raise ValueError(p)
 desc=subprocess.check_output(['readelf','-Wld',p],text=True)
 needs=sorted(re.findall(r'\(NEEDED\).*?\[(.*?)\]',desc))
 aligns=[int(line.split()[-1],16) for line in desc.splitlines() if line.strip().startswith('LOAD ')]
 allowed={'libm.so','libc.so','libdl.so','libz.so','libpython3.12.so.1.0','libluma_crypto.so','liblog.so'}
 if not aligns or min(aligns)<16384 or set(needs)-allowed or 'TEXTREL' in desc:raise ValueError((p,needs,aligns))
 return dict(bytes=len(b),sha256=sha(b),machine=abis[a],needed=needs,alignment=min(aligns))
meta=json.loads((project/'android/native-runtime/manifest.json').read_text())
evidence={}
output=dest/'luma-ndk-r2.aar'
with zipfile.ZipFile(output.with_suffix('.partial'),'w') as out:
 for a in abis:
  passes=[]
  for run in ['first','one']:
   base=Path(run)
   subprocess.run(['bash','share.sh',a,run],check=True)
   package(a,base)
   d=base/a/'out'
   passes.append({str(f.relative_to(d)):check(f,a) for f in sorted(d.rglob('*')) if f.is_file()})
  if passes[0]!=passes[1]:
   raise ValueError((a,[k for k in passes[0] if passes[0][k]!=passes[1].get(k)]))
  evidence[a]=passes[0]
  for n in meta['abis'][a]:
   data=(dest/'first'/a/n).read_bytes()
   if data!=(dest/'one'/a/n).read_bytes():raise ValueError((a,n))
   meta['abis'][a][n]=dict(bytes=len(data),sha256=sha(data))
   out.writestr(zipfile.ZipInfo('jni/'+a+'/'+n),data)
output.with_suffix('.partial').replace(output)
proof=dest/'linux-evidence.json'
proof.write_text(json.dumps(dict(identical_builds=2,elf=evidence),indent=2,sort_keys=True)+'\n')
meta.update(runtime_version='0.18.1-ndk-r2',status='local-source-rebuild',rebuilt_from_source=True,note='NDK r28c Linux, API 31. Two matching builds. No upstream Termux binary inputs.',source_aar=dict(path=str(output.relative_to(project)),sha256=sha(output.read_bytes())),evidence_sha256=sha(proof.read_bytes()))
(dest/'manifest.json').write_text(json.dumps(meta,indent=2,sort_keys=True)+'\n')
print('PASS',sum(map(len,evidence.values())),meta['source_aar'])
