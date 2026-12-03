#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
qemu_dir="${QEMU_K230_DIR:-$HOME/qemu-k230}"
images_dir="$repo_root/build/k230/images"
qemu="$qemu_dir/qemu-system-riscv64"
firmware="$qemu_dir/firmware/opensbi-riscv64-generic-fw_dynamic.bin"
dtb="$qemu_dir/images/k230-canmv.dtb"
kernel="$images_dir/rtthread.bin"
rootfs="$images_dir/rootfs.img"

if [[ ! -x "$qemu" ]]; then
    printf 'K230 QEMU executable not found: %s\n' "$qemu" >&2
    exit 1
fi

for input in "$firmware" "$dtb" "$kernel" "$rootfs"; do
    if [[ ! -f "$input" ]]; then
        printf 'K230 boot input not found: %s\n' "$input" >&2
        exit 1
    fi
done

printf 'K230 QEMU: kernel=%s rootfs=%s\n' "$kernel" "$rootfs" >&2
printf 'Note: -initrd loads the ext4 image into RAM; this QEMU K230 model has no SDHCI, so RT-Thread cannot mount it as sd0p0.\n' >&2

exec "$qemu" -M k230 \
    -bios "$firmware" \
    -kernel "$kernel" \
    -dtb "$dtb" \
    -initrd "$rootfs" \
    -nographic -no-reboot "$@"
