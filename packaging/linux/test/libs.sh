#!/bin/sh
# Which shared libraries does the AppImage expect the computer to provide? Runs in a bare ubuntu:22.04 (nothing
# installed): unpacks the AppImage and asks ldd about every program and library inside it. Every "not found" is a
# library the AppImage doesn't carry. (Libraries loaded later by name, like Qt's plugins' own needs, are included
# because the plugins are files inside too; the NVIDIA driver's libcuda.so.1 is expected to be missing here.)
#   sh libs.sh /appimage/Caster.Ink-<version>-x86_64.AppImage
set -eu
cd /tmp
"$1" --appimage-extract > /dev/null
ROOT=/tmp/squashfs-root
echo "unpacked: $(du -sh "$ROOT" | cut -f1), $(find "$ROOT" -type f | wc -l) files"
find "$ROOT" -type f \( -name '*.so' -o -name '*.so.*' -o -perm -u+x \) > /tmp/candidates.txt
echo "files checked: $(wc -l < /tmp/candidates.txt)"
while read -r f; do
    ldd "$f" 2>/dev/null | grep 'not found' | sed "s|^|$(basename "$f"): |" || true
done < /tmp/candidates.txt > /tmp/missing.txt
echo "=== libraries not found, with how many files ask for each"
sed 's/^[^:]*: *//; s/ =>.*//' /tmp/missing.txt | sort | uniq -c | sort -rn
echo "=== which files ask for them (first 3 per library)"
sed 's/ =>.*//' /tmp/missing.txt | awk -F': *' '{ n[$2]++; if (n[$2] <= 3) print $2 "  <-  " $1 }' | sort
