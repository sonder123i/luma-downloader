from pack import *
import os,struct,subprocess,re
from pathlib import Path
abis={'arm64-v8a':183,'armeabi-v7a':40,'x86':3,'x86_64':62}
target_api=int(os.environ.get('LUMA_ANDROID_API','29'))
runtime_ver=os.environ.get('LUMA_RUNTIME_VERSION','0.18.1-ndk-r3')
aar_name=os.environ.get('LUMA_AAR_NAME','luma-ndk-r3.aar')
def android_api_level(b,p):
 cls=b[4]
 if cls==2:
  e_shoff=struct.unpack_from('<Q',b,40)[0]
  e_shentsize,e_shnum=struct.unpack_from('<HH',b,58)
  hdr=lambda off:(struct.unpack_from('<I',b,off+4)[0],*struct.unpack_from('<QQ',b,off+24))
 elif cls==1:
  e_shoff=struct.unpack_from('<I',b,32)[0]
  e_shentsize,e_shnum=struct.unpack_from('<HH',b,46)
  hdr=lambda off:(struct.unpack_from('<I',b,off+4)[0],*struct.unpack_from('<II',b,off+16))
 else:
  raise ValueError(('bad elf class',p))
 for i in range(e_shnum):
  sh_type,sh_offset,sh_size=hdr(e_shoff+i*e_shentsize)
  if sh_type!=7:continue
  sec=b[sh_offset:sh_offset+sh_size]
  pos=0
  while pos+12<=len(sec):
   namesz,descsz,ntype=struct.unpack_from('<III',sec,pos)
   pos+=12
   owner=sec[pos:pos+namesz].rstrip(b'\x00')
   pos+=(namesz+3)&~3
   desc=sec[pos:pos+descsz]
   pos+=(descsz+3)&~3
   if owner==b'Android' and ntype==1 and len(desc)>=4:
    return struct.unpack_from('<I',desc,0)[0]
 raise ValueError(('missing .note.android.ident',p))
def check(p,a):
 b=p.read_bytes()
 if b[:4]!=b'\x7fELF' or int.from_bytes(b[18:20],'little')!=abis[a]:raise ValueError(p)
 api_level=android_api_level(b,p)
 if api_level>target_api:raise ValueError((p,'android_api',api_level,'exceeds',target_api))
 desc=subprocess.check_output(['readelf','-Wld',p],text=True)
 needs=sorted(re.findall(r'\(NEEDED\).*?\[(.*?)\]',desc))
 aligns=[int(line.split()[-1],16) for line in desc.splitlines() if line.strip().startswith('LOAD ')]
 allowed={'libm.so','libc.so','libdl.so','libz.so','libpython3.12.so.1.0','libluma_crypto.so','liblog.so'}
 if not aligns or min(aligns)<16384 or set(needs)-allowed or 'TEXTREL' in desc:raise ValueError((p,needs,aligns))
 return dict(bytes=len(b),sha256=sha(b),machine=abis[a],android_api=api_level,needed=needs,alignment=min(aligns))
meta=json.loads((project/'android/native-runtime/manifest.json').read_text())
evidence={}
output=dest/aar_name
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
meta.update(min_sdk=target_api,runtime_version=runtime_ver,status='local-source-rebuild',rebuilt_from_source=True,note=f'NDK r28c Linux, API {target_api}. Two matching builds. No upstream Termux binary inputs.',source_aar=dict(path=str(output.relative_to(project)),sha256=sha(output.read_bytes())),evidence_sha256=sha(proof.read_bytes()))
(dest/'manifest.json').write_text(json.dumps(meta,indent=2,sort_keys=True)+'\n')
print('PASS',sum(map(len,evidence.values())),meta['source_aar'])
