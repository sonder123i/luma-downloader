set -eu
r=${LUMA_BUILD_ROOT:-/opt/luma-api29}
api=${LUMA_ANDROID_API:-29}
cd "$r"
export PATH=$r/tools/android-ndk-r28c/toolchains/llvm/prebuilt/linux-x86_64/bin:/usr/bin:/bin
a=$1
case $a in
arm64-v8a) c=aarch64-linux-android;;
armeabi-v7a) c=armv7a-linux-androideabi;;
x86) c=i686-linux-android;;
x86_64) c=x86_64-linux-android;;
*) exit 2;;
esac
cd "$2/$a"
cc=${c}${api}-clang
flags="-shared -Wl,-z,max-page-size=16384,-z,now,-z,relro,--no-undefined"
$cc $flags -Wl,-soname,libluma_crypto.so,--whole-archive p/lib/libcrypto.a -Wl,--no-whole-archive -ldl -o out/libluma_crypto.so
$cc $flags py/Modules/_hashopenssl.o -Lout -lluma_crypto -Lpy -lpython3.12 -o out/lib-dynload/_hashlib.cpython-312.so
$cc $flags py/Modules/_ssl.o p/lib/libssl.a -Lout -lluma_crypto -Lpy -lpython3.12 -o out/lib-dynload/_ssl.cpython-312.so
llvm-strip out/libluma_crypto.so out/lib-dynload/{_ssl,_hashlib}.cpython-312.so
