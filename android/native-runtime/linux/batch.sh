set -eu
cd /opt/luma
for b in one two; do
 for a in arm64-v8a armeabi-v7a x86 x86_64; do
  timeout 1200 bash cross.sh "$a" "$b"
 done
done
