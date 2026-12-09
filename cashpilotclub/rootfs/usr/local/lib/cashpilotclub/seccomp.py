"""A seccomp filter that puts back the part of Docker's default profile that guards the uid boundary.

Supervisor starts every add-on with ``seccomp=unconfined``. This add-on runs the
dashboard, the worker and the socket proxy as three users in one container, and
only the proxy may open the Docker socket. A process that could make a new user
namespace, mount, trace another process or load a kernel module could cross
that line, so each child loads this filter before it runs its program.

The filter allows everything except the calls below, which fail with EPERM.
``clone`` is refused only with a namespace flag, ``clone3`` fails with ENOSYS
(its flags sit in memory the filter cannot read, and the C library then falls
back to ``clone``), and a call from another ABI (32-bit, x32) kills the process.

Standard library only: it runs in the launcher before ``exec``.
"""

from __future__ import annotations

import ctypes
import errno
import platform
import struct

# <linux/audit.h>
AUDIT_ARCH = {"x86_64": 0xC000003E, "aarch64": 0xC00000B7}

# Syscall numbers. aarch64 uses the generic table (asm-generic/unistd.h);
# 425 and up are the same on every architecture.
_COMMON = {
    "io_uring_setup": 425,
    "io_uring_enter": 426,
    "io_uring_register": 427,
    "open_tree": 428,
    "move_mount": 429,
    "fsopen": 430,
    "fsconfig": 431,
    "fsmount": 432,
    "fspick": 433,
    "mount_setattr": 442,
}
SYSCALLS = {
    "x86_64": {
        "ptrace": 101,
        "pivot_root": 155,
        "chroot": 161,
        "acct": 163,
        "mount": 165,
        "umount2": 166,
        "swapon": 167,
        "swapoff": 168,
        "reboot": 169,
        "init_module": 175,
        "delete_module": 176,
        "kexec_load": 246,
        "add_key": 248,
        "request_key": 249,
        "keyctl": 250,
        "unshare": 272,
        "perf_event_open": 298,
        "name_to_handle_at": 303,
        "open_by_handle_at": 304,
        "setns": 308,
        "process_vm_readv": 310,
        "process_vm_writev": 311,
        "finit_module": 313,
        "kexec_file_load": 320,
        "bpf": 321,
        "userfaultfd": 323,
        "clone": 56,
        "clone3": 435,
        **_COMMON,
    },
    "aarch64": {
        "umount2": 39,
        "mount": 40,
        "pivot_root": 41,
        "chroot": 51,
        "acct": 89,
        "unshare": 97,
        "kexec_load": 104,
        "init_module": 105,
        "delete_module": 106,
        "ptrace": 117,
        "reboot": 142,
        "add_key": 217,
        "request_key": 218,
        "keyctl": 219,
        "swapon": 224,
        "swapoff": 225,
        "perf_event_open": 241,
        "name_to_handle_at": 264,
        "open_by_handle_at": 265,
        "setns": 268,
        "process_vm_readv": 270,
        "process_vm_writev": 271,
        "finit_module": 273,
        "bpf": 280,
        "userfaultfd": 282,
        "kexec_file_load": 294,
        "clone": 220,
        "clone3": 435,
        **_COMMON,
    },
}

#: Refused outright with EPERM.
DENIED = tuple(name for name in SYSCALLS["x86_64"] if name not in ("clone", "clone3"))

# CLONE_NEWTIME | CLONE_NEWNS | CLONE_NEWCGROUP | CLONE_NEWUTS | CLONE_NEWIPC
# | CLONE_NEWUSER | CLONE_NEWPID | CLONE_NEWNET
CLONE_NAMESPACES = 0x00000080 | 0x00020000 | 0x02000000 | 0x04000000 | 0x08000000 | 0x10000000 | 0x20000000 | 0x40000000
X32_SYSCALL_BIT = 0x40000000

# <linux/filter.h>, <linux/seccomp.h>
BPF_LD_W_ABS = 0x20
BPF_JEQ_K = 0x15
BPF_JGE_K = 0x35
BPF_JSET_K = 0x45
BPF_RET_K = 0x06
RET_KILL_PROCESS = 0x80000000
RET_ERRNO = 0x00050000
RET_ALLOW = 0x7FFF0000
OFF_NR, OFF_ARCH, OFF_ARG0 = 0, 4, 16  # struct seccomp_data, little-endian low word of args[0]

PR_SET_NO_NEW_PRIVS = 38
PR_SET_SECCOMP = 22
SECCOMP_MODE_FILTER = 2


def _ins(code: int, k: int, jt: int = 0, jf: int = 0) -> tuple[int, int, int, int]:
    return (code, jt, jf, k)


def program(machine: str | None = None) -> list[tuple[int, int, int, int]]:
    """The filter for ``machine`` (``platform.machine()`` by default) as (code, jt, jf, k) tuples."""
    machine = machine or platform.machine()
    if machine not in SYSCALLS:
        raise RuntimeError(f"no seccomp filter for {machine}")
    nrs = SYSCALLS[machine]
    eperm = RET_ERRNO | errno.EPERM
    prog = [
        _ins(BPF_LD_W_ABS, OFF_ARCH),
        _ins(BPF_JEQ_K, AUDIT_ARCH[machine], jt=1),
        _ins(BPF_RET_K, RET_KILL_PROCESS),
        _ins(BPF_LD_W_ABS, OFF_NR),
    ]
    if machine == "x86_64":
        # x32 calls carry this bit and the same arch; they would skip every check below.
        prog += [_ins(BPF_JGE_K, X32_SYSCALL_BIT, jf=1), _ins(BPF_RET_K, RET_KILL_PROCESS)]
    for name in DENIED:
        prog += [_ins(BPF_JEQ_K, nrs[name], jf=1), _ins(BPF_RET_K, eperm)]
    prog += [
        _ins(BPF_JEQ_K, nrs["clone3"], jf=1),
        _ins(BPF_RET_K, RET_ERRNO | errno.ENOSYS),
        _ins(BPF_JEQ_K, nrs["clone"], jf=3),
        _ins(BPF_LD_W_ABS, OFF_ARG0),
        _ins(BPF_JSET_K, CLONE_NAMESPACES, jf=1),
        _ins(BPF_RET_K, eperm),
        _ins(BPF_RET_K, RET_ALLOW),
    ]
    return prog


def run(prog: list[tuple[int, int, int, int]], nr: int, arch: int, arg0: int = 0) -> int:
    """Evaluate ``prog`` the way the kernel would, for the tests."""
    data = {OFF_NR: nr, OFF_ARCH: arch, OFF_ARG0: arg0 & 0xFFFFFFFF}
    acc, pc = 0, 0
    while True:
        code, jt, jf, k = prog[pc]
        if code == BPF_LD_W_ABS:
            acc = data[k]
        elif code == BPF_RET_K:
            return k
        elif code == BPF_JEQ_K:
            pc += jt if acc == k else jf
        elif code == BPF_JGE_K:
            pc += jt if acc >= k else jf
        elif code == BPF_JSET_K:
            pc += jt if acc & k else jf
        else:
            raise ValueError(f"unknown instruction {code:#x}")
        pc += 1


def install(machine: str | None = None) -> None:
    """Set no_new_privs and load the filter into this process. Irreversible."""
    prog = program(machine)
    buf = b"".join(struct.pack("=HBBI", *ins) for ins in prog)
    filt = ctypes.create_string_buffer(buf)

    class SockFprog(ctypes.Structure):
        _fields_ = [("len", ctypes.c_ushort), ("filter", ctypes.c_void_p)]

    fprog = SockFprog(len(prog), ctypes.cast(filt, ctypes.c_void_p))
    libc = ctypes.CDLL(None, use_errno=True)
    libc.prctl.argtypes = [ctypes.c_int, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong]
    if libc.prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) != 0:
        raise OSError(ctypes.get_errno(), "prctl(PR_SET_NO_NEW_PRIVS)")
    if libc.prctl(PR_SET_SECCOMP, SECCOMP_MODE_FILTER, ctypes.addressof(fprog), 0, 0) != 0:
        raise OSError(ctypes.get_errno(), "prctl(PR_SET_SECCOMP)")
