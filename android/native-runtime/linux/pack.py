import os,sys,hashlib,zipfile,io,json,shutil
from pathlib import Path
project=Path('/mnt/e/link')
root=project/'build/android-0.1.0-beta.1'
dest=root/os.environ.get('LUMA_OUT_DIR','native-linux-api29')
build_root=os.environ.get('LUMA_BUILD_ROOT','/opt/luma-api29').rstrip('/')
dest.mkdir(exist_ok=True)
sha=lambda x: hashlib.sha256(x).hexdigest()
import tarfile
cert=Path('src/certifi.whl')
assert sha(cert.read_bytes())=='7422df25243767b9877031a2248cb14d09ddac9beee846f4cef3d5c9191d488f'
ca=zipfile.ZipFile(cert).read('certifi/cacert.pem')
def put(z,path,data,mode=0o100644):
 i=zipfile.ZipInfo(path)
 i.external_attr=mode<<16
 z.writestr(i,data,zipfile.ZIP_DEFLATED,9)
def package(a,base):
 d=base/a/'out'
 lib='usr/lib/python3.12/'
 site=lib+'site-packages/'
 b=io.BytesIO()
 with zipfile.ZipFile(b,'w') as z:
  put(z,'usr/lib/libluma_crypto.so',(d/'libluma_crypto.so').read_bytes())
  put(z,'usr/etc/tls/cert.pem',ca)
  put(z,'usr/lib/libpython3.12.so.1.0',(d/'libpython3.12.so.1.0').read_bytes())
  put(z,'usr/lib/libpython3.12.so',b'libpython3.12.so.1.0',0o120777)
  cfg,=(d.parent/'py/build').glob('lib.*/_sysconfigdata*.py')
  put(z,lib+cfg.name,cfg.read_bytes().replace((build_root+'/one/').encode(),b'/build/'))
  for f in sorted((d/'lib-dynload').glob('*.so')):
   put(z,lib+'lib-dynload/'+f.name,f.read_bytes())
  for f in sorted(Path('src/py/Lib').rglob('*.py')):
   n=f.relative_to('src/py/Lib')
   if set(n.parts)&{'test','tests','idlelib','ensurepip','tkinter','turtledemo','site-packages','venv'}: continue
   put(z,lib+str(n),f.read_bytes())
  for name,key in [('pycryptodomex','Cryptodome'),('mutagen-git','mutagen')]:
   with tarfile.open('src/'+name+'.tgz') as t:
    for m in t:
     if m.isfile() and '/'+key+'/' in m.name and m.name.endswith('.py') and '/SelfTest/' not in m.name:
      put(z,site+key+'/'+m.name.split('/'+key+'/',1)[1],t.extractfile(m).read())
  for f in sorted((d/'site-packages').rglob('*.so')):
   put(z,lib+str(f.relative_to(d)),f.read_bytes())
 target=dest/base.name/a
 target.mkdir(parents=True,exist_ok=True)
 (target/'libpython.zip.so').write_bytes(b.getvalue())
 for n in ['libqjs.so','libpython.so']:shutil.copyfile(d/n,target/n)
 print(a,len(b.getvalue()))
if __name__=='__main__':
    for a in sys.argv[1:]:package(a,Path('one'))
