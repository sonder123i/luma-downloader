"""Compare shipped native objects to the pinned runtime and Gradle AAR entries."""
import zipfile,hashlib,os,json,sys,subprocess,tempfile
from pathlib import Path
root=Path.cwd()
android=root/'android'
stage=root/'build/android-0.1.0-beta.1'
cache=Path(os.environ.get('GRADLE_USER_HOME',Path.home()/'.gradle'))/'caches/modules-2/files-2.1'
manifest=json.loads((android/'native-runtime/manifest.json').read_text())
sha=lambda b:hashlib.sha256(b).hexdigest()
def check(ok,key):
    if not ok:raise ValueError(key)
def inventory():
    entries={}
    for line in (android/'build/reports/android-runtime.txt').read_text().splitlines():
        group,name,version=line.split(':')
        if group not in {'androidx.datastore','androidx.graphics','io.github.neoruaa.glasmio'}:continue
        for file in (cache/group/name/version).glob('*/*.aar'):
            with zipfile.ZipFile(file) as z:
                for k in z.namelist():
                    if k.startswith('jni/') and k.endswith('.so'):
                        key='lib/'+k[4:]
                        data=z.read(k)
                        entries[key]=(data,dict(coordinate=line,aar_sha256=sha(file.read_bytes()),input_sha256=sha(data)))
    return entries
def inspect(apk,entries):
    lite='Lite-' in apk.name
    arches=set(manifest['abis']) if 'universal' in apk.name else {k for k in manifest['abis'] if apk.name.endswith('-'+k+'.apk')}
    check(arches,apk.name)
    result={'apk_sha256':sha(apk.read_bytes()),'bytes':apk.stat().st_size,'libraries':{}}
    with zipfile.ZipFile(apk) as z:
        names=z.namelist()
        check(len(names)==len(set(names)) and z.testzip()==None,'corrupt or duplicate entry')
        check(not any(n.endswith('.sfc') for n in names),'obsolete icon data')
        check(('assets/extractor.pyz' in names)!=lite,'engine mismatch')
        check(not lite or not any(n.endswith('.links') for n in names),'lite runtime links')
        check(not lite or 'yt_dlp' not in z.read('assets/third_party_licenses.txt').decode(),'lite notices')
        if not lite:
            for name in ['extractor.pyz']+[abi+'.links' for abi in arches]:
                check(z.read('assets/'+name)==(android/'build/generated/webEngine/assets'/name).read_bytes(),name)
        for n in names:
            if not n.endswith('.so'):continue
            _,abi,base=n.split('/')
            check(abi in arches,n)
            actual=sha(z.read(n))
            if n in entries:
                raw,record=entries[n]
                record=record.copy()
                if actual!=record['input_sha256']:
                    with tempfile.TemporaryDirectory() as td:
                        f=Path(td)/base
                        for ver in ['28.2.13676358','27.0.12077973']:
                            tool=Path(os.environ['ANDROID_HOME'])/'ndk'/ver/'toolchains/llvm/prebuilt/windows-x86_64/bin/llvm-strip.exe'
                            f.write_bytes(raw)
                            subprocess.run([tool,'--strip-unneeded',f],check=True,timeout=12)
                            if sha(f.read_bytes())==actual:
                                record['strip']=ver
                                break
                        else:raise ValueError('strip mismatch: '+n)
            else:
                check(not lite and manifest['abis'][abi][base]['sha256']==actual,n)
                record={'runtime':manifest['runtime_version']}
            result['libraries'][n]=dict(record,apk_sha256=actual)
        check(len(result['libraries'])==len(arches)*(3 if lite else 6),apk.name)
    print(apk.name,result['bytes'],len(result['libraries']),flush=True)
    return result
if __name__=='__main__':
    entries=inventory()
    print('AAR libs',len(entries),flush=True)
    files=sorted((stage/'release/compact').glob('Luma-*.apk'))
    check(len(files)==6,'six candidates required')
    reports={p.name:inspect(p,entries) for p in files}
    (stage/'source-staging/compact-inventory.json').write_text(json.dumps(reports,indent=2)+'\n',encoding='utf8')
