set -Eeuo pipefail
r=${LUMA_BUILD_ROOT:-/opt/luma-api29}
api=${LUMA_ANDROID_API:-29}
export ANDROID_NDK_ROOT=$r/tools/android-ndk-r28c
export PATH=$ANDROID_NDK_ROOT/toolchains/llvm/prebuilt/linux-x86_64/bin:/usr/bin:/bin SOURCE_DATE_EPOCH=1754006400
a=$1
case $a in
arm64-v8a) h=aarch64-linux-android; arch=arm64;;
armeabi-v7a) h=arm-linux-androideabi; arch=arm;;
x86) h=i686-linux-android; arch=x86;;
x86_64) h=x86_64-linux-android; arch=x86_64;;
*) exit 2;;
esac
c=$h
if [ "$arch" = arm ]; then c=armv7a-linux-androideabi; fi
d=$r/${2:-one}/$a
if [ "${2:-one}" = two ]; then
  first=$r/one/$a
  if [ ! -e "$r/first/$a" ]; then
    test -f "$first/qjs.done"
    mkdir -p "$r/first"
    mv -T "$first" "$r/first/$a"
  fi
  d=$first
fi
p=$d/p
s=$r/src
mkdir -p $p/{include,lib} $d/{ssl,ffi,py,bz,xz,out}
export CC=${c}${api}-clang CXX=${c}${api}-clang++ LD=ld.lld AR=llvm-ar RANLIB=llvm-ranlib STRIP=llvm-strip
export CFLAGS="-fPIC -O2 -fstack-protector-strong -D_FORTIFY_SOURCE=2 -ffile-prefix-map=$d=/build" LDFLAGS="-Wl,-z,max-page-size=16384,-z,now,-z,relro -L$p/lib"
export PKG_CONFIG_LIBDIR=$p/lib/pkgconfig
run(){
  if ! test -e "$d/$1.done"; then
    echo "$a $1 $(date -u)"
    step=$1
    (cd $d; "$1") >$d/$1.log 2>&1
    touch "$d/$1.done"
  fi
}
trap 'tail -12 "$d/$step.log" 2>/dev/null|cut -c1-190 || true' ERR
ssl(){
 cd ssl
 test -f Makefile || env -u CC -u CXX -u LD -u AR -u RANLIB $s/ssl/Configure android-$arch -D__ANDROID_API__=$api no-shared no-tests no-apps no-docs no-module --prefix=$p --libdir=lib
 make -j2 build_libs
 cp libcrypto.a libssl.a $p/lib/
 cp -r $s/ssl/include/openssl $p/include/
 cp -r include/openssl $p/include/
}
run ssl
ffi(){
 cd ffi
 $s/ffi/configure --host=$h --prefix=$p --disable-shared --enable-static --with-pic --disable-docs
 make -j2
 make install
}
xz(){
 cmake -S $s/xz -B xz -G Ninja -DCMAKE_SYSTEM_NAME=Linux -DCMAKE_SYSTEM_PROCESSOR=$arch -DCMAKE_INSTALL_PREFIX=$p -DBUILD_SHARED_LIBS=OFF -DCMAKE_POSITION_INDEPENDENT_CODE=ON -DXZ_TOOL_XZ=OFF -DXZ_TOOL_XZDEC=OFF -DXZ_TOOL_LZMADEC=OFF -DXZ_TOOL_LZMAINFO=OFF -DBUILD_TESTING=OFF -DXZ_DOC=OFF -DXZ_NLS=OFF
 cmake --build xz -j2
 cmake --install xz
}
deps(){
 cd bz
 $CC $CFLAGS -c $s/bz/{blocksort,huffman,crctable,randtable,compress,decompress,bzlib}.c
 llvm-ar rcs $p/lib/libbz2.a *.o
 cp $s/bz/bzlib.h $p/include/
 $CC $CFLAGS -DSQLITE_ENABLE_FTS5 -DSQLITE_ENABLE_RTREE -c $r/hostsql/sqlite3.c -o sqlite.o
 llvm-ar rcs $p/lib/libsqlite3.a sqlite.o
 cp $r/hostsql/sqlite3.h $p/include/
}
qjs(){
 cd $s/qjs
 $CC $CFLAGS $LDFLAGS -fPIE -pie -D_GNU_SOURCE -DCONFIG_VERSION='"2025-04-26"' qjs.c repl.c quickjs.c dtoa.c libregexp.c libunicode.c cutils.c quickjs-libc.c -lm -ldl -o $d/out/libqjs.so
 llvm-strip $d/out/libqjs.so
}
py(){
 cd py
 export CPPFLAGS="-I$p/include" LIBFFI_LIBS=-lffi LIBFFI_CFLAGS="-I$p/include" LIBSQLITE3_LIBS="-lsqlite3 -lm" LIBSQLITE3_CFLAGS="-I$p/include" BZIP2_LIBS=-lbz2 LIBLZMA_LIBS=-llzma
 test -f Makefile || $s/py/configure --prefix=/usr --build=x86_64-linux-gnu --host=$h --with-build-python=/usr/bin/python3.12 --with-openssl=$p --without-ensurepip --enable-shared --disable-test-modules --without-static-libpython --without-readline ac_cv_file__dev_ptmx=yes ac_cv_file__dev_ptc=no ac_cv_func_wcsftime=no ac_cv_func_ftime=no ac_cv_func_faccessat=no ac_cv_func_linkat=no ac_cv_buggy_getaddrinfo=no ac_cv_little_endian_double=yes ac_cv_working_tzset=yes
 make -j2 python sharedmods
 cp python $d/out/libpython.so
 cp libpython3.12.so.1.0 $d/out/
 mkdir -p $d/out/lib-dynload
 cp Modules/*.so $d/out/lib-dynload/
 llvm-strip $d/out/lib*so* $d/out/lib-dynload/*.so
}
run ffi
run xz
run deps
run py
run qjs
echo "$a OK"
