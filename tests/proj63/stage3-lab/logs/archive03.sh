cp "$o/arch/x86/boot/bzImage" "$o/.config" "$o/System.map" "$o/Module.symvers" kernel/locking/{rwsem.c,rwbase_rt.c,rtmutex.c,Makefile} "$KA_RUN/"
if [[ -n ${KA_UDF:-} ]]; then
  cp fs/udf/{Kconfig,udf_sb.h,inode.c,super.c} "$KA_RUN/"
  if [[ -n ${KA_UDF_DIAG:-} ]]; then patch -R -p1 --batch --fuzz=0 < "$t/udf-diag.patch"; fi
fi
sha256sum -c "$KA_LAB/functional.sha256"
cd "$KA_RUN"
sha256sum .config bzImage System.map Module.symvers Makefile *.c > files.sha256
date -Is > built
