"""Offline Windows NDK rebuild of the Cryptodome ctypes modules only. Run from repository root."""
from pathlib import Path
import ast,hashlib,io,json,os,subprocess,tarfile,zipfile,tempfile
root=Path.cwd()
stage=root/'build/android-0.1.0-beta.1'
src=stage/'native-review/pycryptodomex.tgz'
aar=root/'.tools/downloads/youtubedl-android-0.18.1.aar'
out=stage/'native-rebuilt'
out.mkdir(exist_ok=True)
ndk=Path(os.environ['ANDROID_HOME'])/'ndk/28.2.13676358/toolchains/llvm/prebuilt/windows-x86_64/bin'
sha=lambda b:hashlib.sha256(b).hexdigest()
def require(cond,msg):
    if not cond: raise ValueError(msg)
require(sha(src.read_bytes())=='71909758f010c82bc99b0abf4ea12012c98962fbf0583c2164f8b84533c2e4da','unexpected source')
require(sha(aar.read_bytes())=='579b5fb480892b1abc2b218c2089699d52759cc8d7ba256bf876453f0365faef','unexpected AAR')
targets={'arm64-v8a':'aarch64-linux-android','armeabi-v7a':'armv7a-linux-androideabi','x86':'i686-linux-android','x86_64':'x86_64-linux-android'}
def run(args,wd):
    return subprocess.check_output(args,cwd=wd,timeout=60,text=True,encoding='utf8')
def exports(path):
    result=run([ndk/'llvm-nm.exe','-D','--defined-only','-j',path],path.parent)
    return {s for s in result.splitlines() if not s.startswith(('_','PyInit_'))}
report={'source_sha256':sha(src.read_bytes()),'base_aar_sha256':sha(aar.read_bytes()),'ndk':'28.2.13676358','compiler':sha((ndk/'clang.exe').read_bytes()),'modules':{}}
with tempfile.TemporaryDirectory(dir=out) as temp,zipfile.ZipFile(aar) as orig:
    wd=Path(temp)
    with tarfile.open(src) as tf:
        for member in tf:
            if not member.isfile():continue
            path=member.name.split('/',1)[-1]
            if path.startswith('src/') or path=='setup.py':
                dest=wd/path
                require(dest.resolve().is_relative_to(wd.resolve()),path)
                dest.parent.mkdir(parents=True,exist_ok=True)
                dest.write_bytes(tf.extractfile(member).read())
    configs={}
    for node in ast.walk(ast.parse((wd/'setup.py').read_text('utf8'))):
        if isinstance(node,ast.Call) and getattr(node.func,'id','')=='Extension':
            key=node.args[0].value.replace('Crypto.', 'Cryptodome.').replace('.','/')+'.abi3.so'
            configs[key]={k.arg:ast.literal_eval(k.value) for k in node.keywords}
    manifest=json.loads((root/'android/native-runtime/upstream-manifest.json').read_text('utf8'))
    assembled=out/'luma-ndk-r1.aar'
    with zipfile.ZipFile(assembled,'w') as build:
        for abi,target in targets.items():
            bits=64 if '64' in abi else 32
            args=['--target='+target+'31','-shared','-fPIC','-O2','-fstack-protector-strong','-D_FORTIFY_SOURCE=2','-Wl,-z,relro,-z,now,-z,max-page-size=16384,--no-undefined,--build-id=sha1','-s','-DHAVE_STDINT_H','-DPYCRYPTO_LITTLE_ENDIAN','-DSYS_BITS='+str(bits),'-DLTC_NO_ASM','-DHAVE_POSIX_MEMALIGN','-DNO_CPYTHON_MODULE']
            if bits==64:args+=['-DHAVE_UINT128']
            if abi.startswith('x86'):args+=['-DHAVE_CPUID_H','-DHAVE_X86INTRIN_H','-DUSE_SSE2','-msse2']
            prefix='jni/'+abi+'/'
            modules=report['modules'][abi]={}
            buf=io.BytesIO()
            with zipfile.ZipFile(io.BytesIO(orig.read(prefix+'libpython.zip.so'))) as runtime,zipfile.ZipFile(buf,'w') as rebuilt:
                for obj in runtime.infolist():
                    path=obj.filename
                    b=runtime.read(obj)
                    if path=='usr/lib/quickjs/libquickjs.a':continue
                    if '/Cryptodome/' in path and path.endswith('.so'):
                        key=path.split('site-packages/')[-1]
                        conf=configs[key]
                        flags=args+['-I'+d for d in conf.get('include_dirs',['src/'])]
                        if '_raw_aesni.' in key:flags+=['-maes']
                        if '_ghash_clmul.' in key:flags+=['-mpclmul','-mssse3','-DHAVE_WMMINTRIN_H','-DHAVE_TMMINTRIN_H']
                        binary=wd/'module.so'
                        print(abi,key,flush=True)
                        before=wd/'base.so'
                        before.write_bytes(b)
                        cmd=flags+conf['sources']+['-o','module.so']
                        run([ndk/'clang.exe',*cmd],wd)
                        missing=exports(before)-exports(binary)
                        require(not missing,(key,missing))
                        b=binary.read_bytes()
                        modules[key]={'sha256':sha(b),'args':cmd}
                    rebuilt.writestr(obj,b,compresslevel=9)
            require(len(modules)==(42 if abi.startswith('x86') else 40),abi)
            print(abi,len(modules),len(buf.getvalue()),flush=True)
            for name in manifest['abis'][abi]:
                b=buf.getvalue() if name=='libpython.zip.so' else orig.read(prefix+name)
                build.writestr(zipfile.ZipInfo(prefix+name),b)
                manifest['abis'][abi][name]={'bytes':len(b),'sha256':sha(b)}
    manifest.update(runtime_version='0.18.1-ndk-r1',status='partial-rebuild-termux-unconfirmed',rebuilt_from_source=False,note='Only Cryptodome extensions rebuilt with NDK r28c. Upstream Termux provenance unconfirmed. Omitted unused static libquickjs.a.',source_aar={'path':assembled.relative_to(root).as_posix(),'sha256':sha(assembled.read_bytes())})
    for name,obj in [('manifest.json',manifest),('modules.json',report)]:
        (out/name).write_text(json.dumps(obj,indent=2,sort_keys=True)+'\n',encoding='utf8',newline='\n')
