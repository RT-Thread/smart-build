"""Serial-console runtime checks for the BusyBox root filesystem base."""


def installation_and_shell(shell):
    shell.command("test -x /bin/busybox && test -L /bin/sh && test -L /bin/ls")
    shell.command("/bin/busybox --list | grep -qx ash")
    shell.command("sh -c 'n=0; for x in 1 2 3; do n=$((n+x)); done; test $n -eq 6'")
    shell.command("sh -c 'false; test $? -eq 1'")


def files_and_pipelines(shell):
    shell.command("mkdir -p /tmp/sbuild-busybox")
    try:
        shell.command("printf 'beta\\nalpha\\nbeta\\n' > /tmp/sbuild-busybox/input")
        shell.command("sort /tmp/sbuild-busybox/input | uniq > /tmp/sbuild-busybox/output")
        shell.command("test $(wc -l < /tmp/sbuild-busybox/output) -eq 2")
        shell.command("grep -qx alpha /tmp/sbuild-busybox/output")
        shell.command("cp /tmp/sbuild-busybox/output /tmp/sbuild-busybox/copy")
        shell.command("cmp /tmp/sbuild-busybox/output /tmp/sbuild-busybox/copy")
        shell.command("ln -s output /tmp/sbuild-busybox/link")
        shell.command("cmp /tmp/sbuild-busybox/output /tmp/sbuild-busybox/link")
        shell.command("mv /tmp/sbuild-busybox/copy /tmp/sbuild-busybox/moved")
        shell.command("test -f /tmp/sbuild-busybox/moved && test ! -e /tmp/sbuild-busybox/copy")
    finally:
        if shell.at_prompt:
            shell.command("rm -rf /tmp/sbuild-busybox")


def mounts_and_processes(shell):
    shell.command("test -r /proc/mounts && test -d /dev/pts && test -d /dev/shm")
    shell.command("mount | grep -q /dev/pts")
    shell.command("ps | grep -q ash")
    shell.command("printf SHM_READY > /dev/shm/sbuild-busybox")
    try:
        shell.command("grep -qx SHM_READY /dev/shm/sbuild-busybox")
    finally:
        if shell.at_prompt:
            shell.command("rm -f /dev/shm/sbuild-busybox")


CASES = (
    ("installation-and-shell", installation_and_shell),
    ("files-and-pipelines", files_and_pipelines),
    ("mounts-and-processes", mounts_and_processes),
)
