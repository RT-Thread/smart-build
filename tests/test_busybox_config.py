from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "packages" / "busybox" / "conf" / "def_config"


# These options either require Linux-only syscalls/ioctls or kernel subsystems
# that are deliberately absent from the RT-Smart machine defconfigs.
SMART_UNSUPPORTED = {
    "CHROOT",
    "MKFIFO",
    "MKNOD",
    "REALPATH",
    "SYNC",
    "CHVT",
    "DEALLOCVT",
    "DUMPKMAP",
    "FGCONSOLE",
    "LOADKMAP",
    "RESET",
    "RESIZE",
    "SETCONSOLE",
    "SETKEYCODES",
    "SETLOGCONS",
    "BOOTCHARTD",
    "RESUME",
    "ADDUSER",
    "ADDGROUP",
    "CHPASSWD",
    "CRYPTPW",
    "MKPASSWD",
    "DELUSER",
    "DELGROUP",
    "GETTY",
    "LOGIN",
    "PASSWD",
    "SU",
    "SULOGIN",
    "CHATTR",
    "FSCK",
    "LSATTR",
    "TUNE2FS",
    "MODPROBE_SMALL",
    "DEPMOD",
    "INSMOD",
    "LSMOD",
    "MODINFO",
    "MODPROBE",
    "RMMOD",
    "DMESG",
    "FALLOCATE",
    "FATATTR",
    "FBSET",
    "FDFORMAT",
    "FDISK",
    "FINDFS",
    "FLOCK",
    "FDFLUSH",
    "FREERAMDISK",
    "FSCK_MINIX",
    "FSFREEZE",
    "FSTRIM",
    "HWCLOCK",
    "LOSETUP",
    "LSPCI",
    "LSUSB",
    "MKFS_MINIX",
    "MKSWAP",
    "NSENTER",
    "PIVOT_ROOT",
    "RDEV",
    "READPROFILE",
    "RTCWAKE",
    "SETARCH",
    "SWAPON",
    "SWAPOFF",
    "SWITCH_ROOT",
    "UNSHARE",
    "DEVFSD",
    "DEVMEM",
    "DEVMEM2",
    "INOTIFYD",
    "LSSCSI",
    "MAKEDEVS",
    "MT",
    "PARTPROBE",
    "READAHEAD",
    "SETFATTR",
    "SETSERIAL",
    "VOLNAME",
    "ARP",
    "ARPING",
    "DNSD",
    "IFUP",
    "IFDOWN",
    "ROUTE",
    "VCONFIG",
    "CHPST",
    "SETUIDGID",
    "ENVUIDGID",
    "KLOGD",
    "POWERTOP",
    "BB_SYSCTL",
}

SMART_UNSUPPORTED_FEATURES = {
    "FEATURE_IFCONFIG_MEMSTART_IOADDR_IRQ",
    "FEATURE_IFCONFIG_HW",
    "FEATURE_FTPD_AUTHENTICATION",
    "FEATURE_HTTPD_SETUID",
    "FEATURE_MOUNT_NFS",
    "FEATURE_MOUNT_CIFS",
    "FEATURE_MOUNT_LOOP",
    "FEATURE_MOUNT_LOOP_CREATE",
    "FEATURE_MAKEDEVS_TABLE",
    "FEATURE_KLOGD_KLOGCTL",
    "FEATURE_KMSG_SYSLOG",
    "FEATURE_UDHCP_8021Q",
}


def _config_values():
    values = {}
    for line in CONFIG.read_text(encoding="utf-8").splitlines():
        if line.startswith("CONFIG_") and "=" in line:
            name, value = line[7:].split("=", 1)
            values[name] = value
        elif line.startswith("# CONFIG_") and line.endswith(" is not set"):
            values[line[9:-11]] = "n"
    return values


def test_smart_unsupported_applets_are_disabled():
    values = _config_values()
    assert all(values.get(name) != "y" for name in SMART_UNSUPPORTED)
    assert all(values.get(name) != "y" for name in SMART_UNSUPPORTED_FEATURES)


def test_smart_rootfs_keeps_symlinks_for_supported_commands():
    values = _config_values()
    for name in (
        "BUSYBOX",
        "STATIC",
        "INSTALL_APPLET_SYMLINKS",
        "INIT",
        "FEATURE_USE_INITTAB",
        "MOUNT",
        "UMOUNT",
        "SHELL_ASH",
        "ASH",
        "PS",
        "UPTIME",
        "FEATURE_UNIX_LOCAL",
    ):
        assert values.get(name) == "y", name
