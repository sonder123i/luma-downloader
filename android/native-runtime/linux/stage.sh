set -eu
cd /opt/luma
test ! -d src/py
mkdir -p src patches logs
python3 - <<'PY'
from pathlib import Path
import hashlib,json,shutil,zipfile
p=Path('/mnt/e/link/build/android-0.1.0-beta.1')
for root,lock in [(p/'native-review',Path('/mnt/e/link/android/licenses/native-sources.json'))]:
 for name,entry in json.loads(lock.read_text()).items():
  if name not in ['openssl.tgz','quickjs.tar.xz','libffi.tgz','sqlite.tgz','xz.tgz','bzip2-git.tgz','Python-3.12.11.tar.xz','termux.zip','certifi.whl','mutagen-git.tgz','pycryptodomex.tgz']:continue
  dest=Path('src')/name
  if not dest.exists():shutil.copyfile(root/name,dest)
  if hashlib.file_digest(dest.open('rb'),'sha256').hexdigest()!=entry['sha256']:raise ValueError(name)
with zipfile.ZipFile('src/termux.zip') as z:
 for n in z.namelist():
  if '/packages/python/' in n and n.endswith('.patch') and Path(n).name[:4] in ('0004','0006','0007','0008','0009','0010'):
   (Path('patches')/Path(n).name).write_bytes(z.read(n))
PY
for pair in bzip2-git.tgz:bz quickjs.tar.xz:qjs libffi.tgz:ffi openssl.tgz:ssl xz.tgz:xz sqlite.tgz:sqlite Python-3.12.11.tar.xz:py; do
 d=src/${pair#*:}
 if ! test -d "$d"; then mkdir "$d"; tar -xf "src/${pair%:*}" --strip-components=1 -C "$d"; fi
done
test -f src/certifi.whl
cd src/py
for p in ../../patches/*.patch; do patch -p1 -f <"$p";done
