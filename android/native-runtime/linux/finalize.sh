set -eu
r=${LUMA_BUILD_ROOT:-/opt/luma-api29}
cd "$r"
for run in first one; do
 for a in arm64-v8a armeabi-v7a x86 x86_64; do test -f "$run/$a/qjs.done"; done
done
python3 crypt.py first one
python3 finish.py
