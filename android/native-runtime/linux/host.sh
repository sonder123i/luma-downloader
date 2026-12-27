set -eu
cd /opt/luma
export PATH=/usr/bin:/bin
test -e src/qjs/repl.c || (cd src/qjs && make -j2 CFLAGS_OPT='-O1 -D_GNU_SOURCE -DCONFIG_VERSION=\"2025-04-26\"' repl.c)
test -e src/ffi/Makefile.in || (cd src/ffi && sed -i 's/^LT_SYS_SYMBOL_USCORE$/lt_cv_sys_symbol_underscore=no/' configure.ac && autoreconf -fi)
mkdir -p hostsql
test -e hostsql/sqlite3.c || (cd hostsql && ../src/sqlite/configure --disable-tcl && make -j2 sqlite3.c)
echo HOST_OK
